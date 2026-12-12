//! The layer's first screen. From the first present until the title shows a
//! picture of its own, the frame is covered with black and the nocx logo,
//! and the title's account-picker prompts are moved from the bottom right of
//! its first screen to just under the logo.
//!
//! The title's first screen is one flat colour ([`KEY`]) with its prompts in
//! the bottom right, and black before and after it. Every [`PROBE_EVERY`]th
//! present while the splash shows, the bottom [`STRIP`] of the back buffer
//! and [`ROWS`] rows above it are read back: a black or flat screen keeps
//! the splash (a flat one also gives the prompts' box), anything else, or the
//! world loading, closes it for the run. `NOCX_SPLASH=0` turns it off.
//!
//! While the pipelines hold the title at its first screen, a bar of their
//! progress stands under the logo in the prompts' place, in place of the
//! panel across the top.
//!
//! Only on an eight-bit back buffer (the SDR swap chain); any other closes it.

use std::sync::atomic::{AtomicBool, AtomicU8, AtomicU32, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use windows::Win32::Graphics::Direct3D12::*;
use windows::Win32::Graphics::Dxgi::Common::*;

use crate::host::transition;
use crate::overlay::{Picture, Texel, encode};

/// The title's empty first screen, and how far off a channel may be.
const KEY: [u8; 3] = [32, 32, 44];
const NEAR: u8 = 11;
/// The part of the frame's height at its bottom where the prompts are.
const STRIP: f32 = 0.20;
/// Rows read above the strip.
const ROWS: u32 = 16;
const PROBE_EVERY: u32 = 6;
/// A boot that never reaches the first screen gives the frame back.
const BOOT_MAX: Duration = Duration::from_secs(180);
/// The logo's width as a part of the output's, and its centre's height.
const LOGO_WIDTH: f32 = 0.42;
const LOGO_CENTRE: f32 = 0.40;
/// Between the logo's bottom and the prompts, a part of the output's height.
const PROMPTS_GAP: f32 = 0.035;

const BOOT: u8 = 0;
const FLAT: u8 = 1;
const CLOSED: u8 = 2;
static STATE: AtomicU8 = AtomicU8::new(BOOT);
static PROBING: AtomicBool = AtomicBool::new(false);
static TICK: AtomicU32 = AtomicU32::new(0);
static STARTED: OnceLock<Instant> = OnceLock::new();
/// The prompts' box in the back buffer (x, y, width, height) and its runs of
/// pixels off the key colour ([`runs`]): only those are copied, so the black
/// shows between the letters.
type Prompts = ([u32; 4], Vec<(u32, u32, u32)>);
static PROMPTS: Mutex<Option<Prompts>> = Mutex::new(None);

static LOGO_PNG: &[u8] = include_bytes!("../../../docs/assets/dragon-logo.png");

fn enabled() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| std::env::var("NOCX_SPLASH").map_or(true, |v| v.trim() != "0"))
}

/// Whether the splash shows (or will, before the first present): the
/// pipelines' bar then goes under its logo instead of across the top.
pub(crate) fn showing() -> bool {
    enabled() && STATE.load(Ordering::Acquire) != CLOSED
}

fn close(why: &str) {
    if STATE.swap(CLOSED, Ordering::AcqRel) != CLOSED {
        tracing::info!("splash: closed: {why}");
    }
}

/// What a probed frame shows.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Screen {
    Black,
    /// The title's first screen, with its prompts' box (x, y, width, height) if any.
    Flat(Option<[u32; 4]>),
    Other,
}

fn near(p: [u8; 3], c: [u8; 3]) -> bool {
    (0..3).all(|i| p[i].abs_diff(c[i]) <= NEAR)
}

/// Judges a frame from `rows` above the strip and the strip itself (`strip`,
/// `width` pixels a row, its first row at back-buffer row `strip_top`).
pub(crate) fn classify(rows: &[[u8; 3]], strip: &[[u8; 3]], width: u32, strip_top: u32) -> Screen {
    let (mut key, mut other) = (0usize, 0usize);
    for &p in rows {
        if near(p, KEY) {
            key += 1;
        } else if !near(p, [0; 3]) {
            other += 1;
        }
    }
    if rows.is_empty() || other * 500 > rows.len() {
        return Screen::Other;
    }
    let (mut x0, mut y0, mut x1, mut y1, mut count) = (u32::MAX, u32::MAX, 0, 0, 0usize);
    for (i, &p) in strip.iter().enumerate() {
        if !near(p, KEY) && !near(p, [0; 3]) {
            let (x, y) = (i as u32 % width, i as u32 / width);
            (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x), y1.max(y));
            count += 1;
        }
    }
    // Prompts are a sliver of a flat screen: a strip that is mostly something else is another screen.
    if count * 100 > strip.len() * 15 {
        return Screen::Other;
    }
    if key * 2 < rows.len() {
        // Black, unless something stands at its bottom (a prompt on black is another screen).
        return if count < 12 { Screen::Black } else { Screen::Other };
    }
    let rows_in_strip = (strip.len() as u32).checked_div(width).unwrap_or(0);
    let boxed = (count >= 12).then(|| {
        let m = 3;
        let (x0, y0) = (x0.saturating_sub(m), y0.saturating_sub(m));
        let (x1, y1) = ((x1 + m).min(width - 1), (y1 + m).min(rows_in_strip.saturating_sub(1)));
        [x0, strip_top + y0, x1 - x0 + 1, y1 - y0 + 1]
    });
    Screen::Flat(boxed)
}

/// The runs of pixels off the key colour inside `boxed` (of the strip, its
/// first row at back-buffer row `strip_top`): row, first and past last
/// column, relative to the box.
pub(crate) fn runs(strip: &[[u8; 3]], width: u32, strip_top: u32, boxed: [u32; 4]) -> Vec<(u32, u32, u32)> {
    let [bx, by, bw, bh] = boxed;
    let mut runs = Vec::new();
    for row in 0..bh {
        let Some(line) = (by + row).checked_sub(strip_top).and_then(|y| strip.get((y * width) as usize..((y + 1) * width) as usize))
        else {
            continue;
        };
        let mut x = 0;
        while x < bw {
            if near(line[(bx + x) as usize], KEY) {
                x += 1;
                continue;
            }
            let start = x;
            while x < bw && !near(line[(bx + x) as usize], KEY) {
                x += 1;
            }
            runs.push((row, start, x));
        }
    }
    runs
}

fn judge(screen: Screen, runs: Vec<(u32, u32, u32)>) {
    match screen {
        Screen::Black => {}
        Screen::Flat(boxed) => {
            if STATE.compare_exchange(BOOT, FLAT, Ordering::AcqRel, Ordering::Acquire).is_ok() {
                tracing::info!(prompts = ?boxed, "splash: the title's first screen is up");
            }
            if let Some(boxed) = boxed {
                let mut prompts = PROMPTS.lock().unwrap_or_else(|e| e.into_inner());
                if prompts.as_ref().is_none_or(|(had, _)| *had != boxed) {
                    tracing::info!(?boxed, runs = runs.len(), "splash: the prompts move under the logo");
                }
                *prompts = Some((boxed, runs));
            }
        }
        Screen::Other => close("the title shows a picture of its own"),
    }
}

/// An eight-bit RGBA picture.
pub(crate) struct Logo {
    pub(crate) width: u32,
    pub(crate) height: u32,
    pub(crate) rgba: Vec<u8>,
}

/// A PNG of eight-bit RGBA, not interlaced (the layer's own logo).
pub(crate) fn decode_png(data: &[u8]) -> Option<Logo> {
    let rest = data.strip_prefix(b"\x89PNG\r\n\x1a\n")?;
    let (mut at, mut size, mut idat) = (0usize, None, Vec::new());
    while at + 12 <= rest.len() {
        let len = u32::from_be_bytes(rest[at..at + 4].try_into().ok()?) as usize;
        let kind = &rest[at + 4..at + 8];
        let body = rest.get(at + 8..at + 8 + len)?;
        match kind {
            b"IHDR" => {
                let w = u32::from_be_bytes(body.get(0..4)?.try_into().ok()?);
                let h = u32::from_be_bytes(body.get(4..8)?.try_into().ok()?);
                if body.get(8..13)? != [8, 6, 0, 0, 0] || w == 0 || h == 0 {
                    return None;
                }
                size = Some((w, h));
            }
            b"IDAT" => idat.extend_from_slice(body),
            b"IEND" => break,
            _ => {}
        }
        at += 12 + len;
    }
    let (width, height) = size?;
    let stride = width as usize * 4;
    let mut raw = vec![0u8; (stride + 1) * height as usize];
    let (out, rc) = zlib_rs::decompress_slice(&mut raw, &idat, zlib_rs::InflateConfig::default());
    if rc != zlib_rs::ReturnCode::Ok || out.len() != (stride + 1) * height as usize {
        return None;
    }
    let mut rgba = vec![0u8; stride * height as usize];
    for y in 0..height as usize {
        let filter = raw[y * (stride + 1)];
        let line = &raw[y * (stride + 1) + 1..(y + 1) * (stride + 1)];
        for x in 0..stride {
            let a = if x >= 4 { rgba[y * stride + x - 4] } else { 0 };
            let b = if y > 0 { rgba[(y - 1) * stride + x] } else { 0 };
            let c = if x >= 4 && y > 0 { rgba[(y - 1) * stride + x - 4] } else { 0 };
            let add = match filter {
                0 => 0,
                1 => a,
                2 => b,
                3 => ((u16::from(a) + u16::from(b)) / 2) as u8,
                4 => {
                    let p = i16::from(a) + i16::from(b) - i16::from(c);
                    let (pa, pb, pc) = ((p - i16::from(a)).abs(), (p - i16::from(b)).abs(), (p - i16::from(c)).abs());
                    if pa <= pb && pa <= pc {
                        a
                    } else if pb <= pc {
                        b
                    } else {
                        c
                    }
                }
                _ => return None,
            };
            rgba[y * stride + x] = line[x].wrapping_add(add);
        }
    }
    Some(Logo { width, height, rgba })
}

fn logo() -> Option<&'static Logo> {
    static LOGO: OnceLock<Option<Logo>> = OnceLock::new();
    LOGO.get_or_init(|| {
        let logo = decode_png(LOGO_PNG);
        if logo.is_none() {
            tracing::warn!("splash: the logo did not decode");
        }
        logo
    })
    .as_ref()
}

/// Where the logo goes in a `width` x `height` output: x, y, width, height.
pub(crate) fn logo_place(width: u32, height: u32, logo: (u32, u32)) -> [u32; 4] {
    let w = ((width as f32 * LOGO_WIDTH).round() as u32).clamp(1, width);
    let h = ((w as u64 * u64::from(logo.1) / u64::from(logo.0.max(1))) as u32).clamp(1, height);
    let y = ((height as f32 * LOGO_CENTRE) as u32).saturating_sub(h / 2);
    [(width - w) / 2, y, w, h]
}

/// The pipelines' bar under the logo, while the title is held: x, y, width, height.
pub(crate) fn bar_place(width: u32, height: u32, logo: [u32; 4]) -> [u32; 4] {
    let (w, h) = ((logo[2] / 2).max(1), ((height as f32 * 0.006) as u32).max(2));
    let y = (logo[1] + logo[3] + (height as f32 * PROMPTS_GAP) as u32).min(height - h);
    [(width - w) / 2, y, w, h]
}
const BAR_TRACK: [u8; 3] = [48, 48, 54];
const BAR_FILL: [u8; 3] = [255, 106, 26];

/// How much of pixel (`x`, `y`) a bar of `height` with round ends, from 0 to
/// `length`, covers: 0 to 16, of 4 x 4 samples.
fn capsule(x: u32, y: u32, length: u32, height: u32) -> u32 {
    let r = height as f32 / 2.0;
    let mut covered = 0;
    for j in 0..4 {
        for i in 0..4 {
            let (px, py) = (x as f32 + (i as f32 + 0.5) / 4.0, y as f32 + (j as f32 + 0.5) / 4.0);
            let cx = px.clamp(r, (length as f32 - r).max(r));
            if (px - cx).powi(2) + (py - r).powi(2) <= r * r {
                covered += 1;
            }
        }
    }
    covered
}

/// The bar, `width` x `height`, filled `filled` pixels from the left, over
/// black: a track with round ends and on it a fill with round ends (at
/// least a circle, once anything is made).
fn bar_picture(width: u32, height: u32, filled: u32) -> Picture {
    let fill = if filled == 0 { 0 } else { filled.clamp(height.min(width), width) };
    let mut pixels = vec![[0u8; 3]; (width * height) as usize];
    for y in 0..height {
        for x in 0..width {
            let track = capsule(x, y, width, height);
            let on = if x < fill { capsule(x, y, fill, height) } else { 0 };
            let p = &mut pixels[(y * width + x) as usize];
            for c in 0..3 {
                let under = u32::from(BAR_TRACK[c]) * (track - on.min(track));
                p[c] = ((under + u32::from(BAR_FILL[c]) * on.min(track)) / 16) as u8;
            }
        }
    }
    Picture { width, height, pixels }
}

/// Where the prompts' box of `size` goes under the logo, if it fits.
pub(crate) fn prompts_place(width: u32, height: u32, logo: [u32; 4], size: (u32, u32)) -> Option<(u32, u32)> {
    let y = logo[1] + logo[3] + (height as f32 * PROMPTS_GAP) as u32;
    (size.0 <= width && y + size.1 <= height).then(|| ((width - size.0) / 2, y))
}

/// Black with the logo, `width` x `height`: each pixel of the logo's place
/// averages a few of the logo's, over black by their alpha.
fn picture(width: u32, height: u32) -> Picture {
    let mut pixels = vec![[0u8; 3]; (width * height) as usize];
    if let Some(logo) = logo() {
        let [lx, ly, lw, lh] = logo_place(width, height, (logo.width, logo.height));
        let (sx, sy) = (logo.width as f32 / lw as f32, logo.height as f32 / lh as f32);
        let n = (sx.max(sy).ceil() as u32).clamp(1, 4);
        for y in 0..lh {
            for x in 0..lw {
                let mut sum = [0u32; 3];
                for j in 0..n {
                    for i in 0..n {
                        let u = (((x as f32 + (i as f32 + 0.5) / n as f32) * sx) as u32).min(logo.width - 1);
                        let v = (((y as f32 + (j as f32 + 0.5) / n as f32) * sy) as u32).min(logo.height - 1);
                        let p = &logo.rgba[((v * logo.width + u) * 4) as usize..][..4];
                        for c in 0..3 {
                            sum[c] += u32::from(p[c]) * u32::from(p[3]) / 255;
                        }
                    }
                }
                let k = n * n;
                pixels[((ly + y) * width + lx + x) as usize] = [(sum[0] / k) as u8, (sum[1] / k) as u8, (sum[2] / k) as u8];
            }
        }
    }
    Picture { width, height, pixels }
}

/// The drawn splash for one output: an upload buffer of the back buffer's layout.
struct Drawn {
    output: (u32, u32, i32),
    buffer: ID3D12Resource,
    footprint: D3D12_PLACED_SUBRESOURCE_FOOTPRINT,
    logo: [u32; 4],
    /// The bar as last drawn (its filled pixels and picture), and its place.
    bar: Option<(u32, ID3D12Resource)>,
    bar_place: [u32; 4],
}

/// `picture` as an upload buffer of `texel`s.
fn uploaded(host: &crate::host::Host, texel: Texel, picture: &Picture) -> Option<ID3D12Resource> {
    let (width, height) = (picture.width, picture.height);
    let pitch = row_pitch(width);
    let (buffer, data) = host.upload_buffer(crate::hostmem::Pool::Upload, pitch * u64::from(height))?;
    // SAFETY: the new buffer is mapped, `pitch` bytes a row for the picture's rows, and nothing reads it yet.
    unsafe { encode(picture, texel, data, pitch as usize) };
    Some(buffer)
}
static DRAWN: Mutex<Option<Drawn>> = Mutex::new(None);
/// The buffer the prompts pass through on the card, and its size.
static PASS: Mutex<Option<(ID3D12Resource, u64)>> = Mutex::new(None);

fn row_pitch(width: u32) -> u64 {
    (u64::from(width) * 4).next_multiple_of(u64::from(D3D12_TEXTURE_DATA_PITCH_ALIGNMENT))
}

fn buffer(device: &ID3D12Device, kind: D3D12_HEAP_TYPE, size: u64, state: D3D12_RESOURCE_STATES) -> Option<ID3D12Resource> {
    let heap = D3D12_HEAP_PROPERTIES { Type: kind, ..Default::default() };
    let desc = D3D12_RESOURCE_DESC {
        Dimension: D3D12_RESOURCE_DIMENSION_BUFFER,
        Width: size,
        Height: 1,
        DepthOrArraySize: 1,
        MipLevels: 1,
        SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        Layout: D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
        ..Default::default()
    };
    let mut made: Option<ID3D12Resource> = None;
    // SAFETY: plain creation of a buffer.
    unsafe { device.CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, None, &mut made) }.ok()?;
    let made = made?;
    let pool = if kind == D3D12_HEAP_TYPE_READBACK { crate::hostmem::Pool::ReadBack } else { crate::hostmem::Pool::Upload };
    crate::hostmem::committed(pool, &heap, &made);
    Some(made)
}

fn texture_at(resource: &ID3D12Resource) -> D3D12_TEXTURE_COPY_LOCATION {
    D3D12_TEXTURE_COPY_LOCATION {
        // SAFETY: a borrowed pointer the location never releases.
        pResource: unsafe { std::mem::transmute_copy(resource) },
        Type: D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX,
        Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { SubresourceIndex: 0 },
    }
}

fn buffer_at(resource: &ID3D12Resource, footprint: D3D12_PLACED_SUBRESOURCE_FOOTPRINT) -> D3D12_TEXTURE_COPY_LOCATION {
    D3D12_TEXTURE_COPY_LOCATION {
        // SAFETY: as above.
        pResource: unsafe { std::mem::transmute_copy(resource) },
        Type: D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT,
        Anonymous: D3D12_TEXTURE_COPY_LOCATION_0 { PlacedFootprint: footprint },
    }
}

fn footprint(offset: u64, format: DXGI_FORMAT, width: u32, height: u32) -> D3D12_PLACED_SUBRESOURCE_FOOTPRINT {
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT {
        Offset: offset,
        Footprint: D3D12_SUBRESOURCE_FOOTPRINT { Format: format, Width: width, Height: height, Depth: 1, RowPitch: row_pitch(width) as u32 },
    }
}

/// A read-back of the strip and the rows above it; judged once the list
/// that copies into it has run (when it is dropped, [`crate::host::retire`]).
pub(crate) struct Probe {
    buffer: ID3D12Resource,
    width: u32,
    strip_top: u32,
    strip_rows: u32,
    rows_at: u64,
    row_stride: u64,
    bgra: bool,
}

impl Probe {
    fn record(device: &ID3D12Device, list: &ID3D12GraphicsCommandList, back: &ID3D12Resource, format: DXGI_FORMAT, width: u32, height: u32) -> Option<Probe> {
        let strip_rows = ((height as f32 * STRIP) as u32).clamp(1, height);
        let strip_top = height - strip_rows;
        let pitch = row_pitch(width);
        let placement = u64::from(D3D12_TEXTURE_DATA_PLACEMENT_ALIGNMENT);
        let rows_at = (pitch * u64::from(strip_rows)).next_multiple_of(placement);
        let row_stride = pitch.next_multiple_of(placement);
        let buffer = buffer(device, D3D12_HEAP_TYPE_READBACK, rows_at + row_stride * u64::from(ROWS), D3D12_RESOURCE_STATE_COPY_DEST)?;
        let from = texture_at(back);
        let strip = D3D12_BOX { left: 0, top: strip_top, front: 0, right: width, bottom: height, back: 1 };
        // SAFETY: an open list; the back buffer is a copy source; every footprint lies inside the buffer.
        unsafe {
            list.CopyTextureRegion(&buffer_at(&buffer, footprint(0, format, width, strip_rows)), 0, 0, 0, &from, Some(&strip));
            for i in 0..ROWS {
                let y = ((2 * i + 1) * strip_top / (2 * ROWS)).min(strip_top.saturating_sub(1));
                let row = D3D12_BOX { left: 0, top: y, front: 0, right: width, bottom: y + 1, back: 1 };
                let to = buffer_at(&buffer, footprint(rows_at + row_stride * u64::from(i), format, width, 1));
                list.CopyTextureRegion(&to, 0, 0, 0, &from, Some(&row));
            }
        }
        Some(Probe { buffer, width, strip_top, strip_rows, rows_at, row_stride, bgra: format == DXGI_FORMAT_B8G8R8A8_UNORM })
    }

    fn read(&self) -> Option<(Screen, Vec<(u32, u32, u32)>)> {
        let total = self.rows_at + self.row_stride * u64::from(ROWS);
        let range = D3D12_RANGE { Begin: 0, End: total as usize };
        let mut data = std::ptr::null_mut();
        // SAFETY: a read-back buffer whose copies have run, mapped for reading.
        unsafe { self.buffer.Map(0, Some(&range), Some(&mut data)) }.ok()?;
        // SAFETY: the mapping covers `total` bytes until the unmap below.
        let bytes = unsafe { std::slice::from_raw_parts(data.cast::<u8>(), total as usize) };
        let pitch = row_pitch(self.width) as usize;
        let pixel = |at: usize| {
            let p = &bytes[at..at + 3];
            if self.bgra { [p[2], p[1], p[0]] } else { [p[0], p[1], p[2]] }
        };
        let w = self.width as usize;
        let strip: Vec<[u8; 3]> =
            (0..self.strip_rows as usize).flat_map(|y| (0..w).map(move |x| (y, x))).map(|(y, x)| pixel(y * pitch + x * 4)).collect();
        let rows: Vec<[u8; 3]> = (0..ROWS as usize)
            .flat_map(|i| (0..w).map(move |x| (i, x)))
            .map(|(i, x)| pixel(self.rows_at as usize + i * self.row_stride as usize + x * 4))
            .collect();
        // SAFETY: mapped above; nothing written.
        unsafe { self.buffer.Unmap(0, Some(&D3D12_RANGE { Begin: 0, End: 0 })) };
        let screen = classify(&rows, &strip, self.width, self.strip_top);
        let runs = match screen {
            Screen::Flat(Some(boxed)) => runs(&strip, self.width, self.strip_top, boxed),
            _ => Vec::new(),
        };
        Some((screen, runs))
    }
}

impl Drop for Probe {
    fn drop(&mut self) {
        if let Some((screen, runs)) = self.read() {
            judge(screen, runs);
        }
        PROBING.store(false, Ordering::Release);
    }
}

/// What a splash's copies read from, kept until the list has run.
pub(crate) struct Held {
    _buffers: Vec<ID3D12Resource>,
    _probe: Option<Probe>,
}

/// Records the splash over the frame in `back` (`width` x `height` of
/// `format`, now in `state`), if it shows. Leaves `back` a copy destination
/// when it records anything.
pub(crate) fn record(
    host: &crate::host::Host,
    list: &ID3D12GraphicsCommandList,
    back: &ID3D12Resource,
    state: &mut D3D12_RESOURCE_STATES,
    format: DXGI_FORMAT,
    width: u32,
    height: u32,
) -> Option<Held> {
    if !enabled() || STATE.load(Ordering::Acquire) == CLOSED {
        return None;
    }
    let texel = match format {
        DXGI_FORMAT_R8G8B8A8_UNORM => Texel::Rgba8,
        DXGI_FORMAT_B8G8R8A8_UNORM => Texel::Bgra8,
        _ => {
            close("the back buffer is not eight-bit");
            return None;
        }
    };
    if crate::frame::world_loaded().is_some() {
        close("the world is loaded");
        return None;
    }
    let started = *STARTED.get_or_init(|| {
        tracing::info!(width, height, "splash: shown");
        Instant::now()
    });
    if STATE.load(Ordering::Acquire) == BOOT && started.elapsed() > BOOT_MAX {
        close("no first screen of the title's in time");
        return None;
    }
    let to = |state: &mut D3D12_RESOURCE_STATES, next: D3D12_RESOURCE_STATES| {
        if *state != next {
            // SAFETY: an open list; `back` is in `state`.
            unsafe { list.ResourceBarrier(&[transition(back, *state, next)]) };
            *state = next;
        }
    };
    let output = (width, height, format.0);
    let mut drawn = DRAWN.lock().unwrap_or_else(|e| e.into_inner());
    if drawn.as_ref().is_none_or(|d| d.output != output) {
        let picture = picture(width, height);
        let pitch = row_pitch(width);
        let (buffer, data) = host.upload_buffer(crate::hostmem::Pool::Upload, pitch * u64::from(height))?;
        // SAFETY: the new buffer is mapped, `pitch` bytes a row for the picture's rows, and nothing reads it yet.
        unsafe { encode(&picture, texel, data, pitch as usize) };
        let logo = logo().map_or([0, height / 3, width, 1], |l| logo_place(width, height, (l.width, l.height)));
        let place = bar_place(width, height, logo);
        *drawn = Some(Drawn { output, buffer, footprint: footprint(0, format, width, height), logo, bar: None, bar_place: place });
    }
    let d = drawn.as_mut()?;
    let held = crate::pipeline::hold_progress();
    let bar = held.and_then(|(made, of)| {
        let [_, _, bw, bh] = d.bar_place;
        let filled = if of == 0 { 0 } else { (u64::from(bw) * made.min(of) / of) as u32 };
        if d.bar.as_ref().is_none_or(|(had, _)| *had != filled) {
            d.bar = Some((filled, uploaded(host, texel, &bar_picture(bw, bh, filled))?));
        }
        d.bar.as_ref().map(|(_, b)| b.clone())
    });
    let d = &*d;
    let mut buffers = vec![d.buffer.clone()];
    buffers.extend(bar.clone());

    let probe = if TICK.fetch_add(1, Ordering::Relaxed).is_multiple_of(PROBE_EVERY) && !PROBING.swap(true, Ordering::AcqRel) {
        to(state, D3D12_RESOURCE_STATE_COPY_SOURCE);
        let probe = Probe::record(&host.device, list, back, format, width, height);
        if probe.is_none() {
            PROBING.store(false, Ordering::Release);
        }
        probe
    } else {
        None
    };

    // While the title is held the bar stands where the prompts go: the title takes no input yet.
    let prompts = if STATE.load(Ordering::Acquire) == FLAT && held.is_none() {
        PROMPTS.lock().unwrap_or_else(|e| e.into_inner()).clone()
    } else {
        None
    };
    let (boxed, runs) = prompts.unzip();
    let moved = boxed
        .filter(|&[x, y, w, h]| w > 0 && h > 0 && x + w <= width && y + h <= height)
        .and_then(|[x, y, w, h]| Some(([x, y, w, h], prompts_place(width, height, d.logo, (w, h))?)));
    let pass = moved.and_then(|([_, _, w, h], _)| {
        let size = row_pitch(w) * u64::from(h);
        let mut pass = PASS.lock().unwrap_or_else(|e| e.into_inner());
        if pass.as_ref().is_none_or(|(_, have)| *have < size) {
            *pass = Some((buffer(&host.device, D3D12_HEAP_TYPE_DEFAULT, size, D3D12_RESOURCE_STATE_COMMON)?, size));
        }
        pass.as_ref().map(|(b, _)| b.clone())
    });
    if let (Some(([x, y, w, h], _)), Some(pass)) = (moved, &pass) {
        to(state, D3D12_RESOURCE_STATE_COPY_SOURCE);
        let src = D3D12_BOX { left: x, top: y, front: 0, right: x + w, bottom: y + h, back: 1 };
        // SAFETY: an open list; the back buffer is a copy source; the footprint fits the pass buffer, which
        // starts each list common and is promoted to a copy destination by the copy.
        unsafe {
            list.CopyTextureRegion(&buffer_at(pass, footprint(0, format, w, h)), 0, 0, 0, &texture_at(back), Some(&src));
            list.ResourceBarrier(&[transition(pass, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_COPY_SOURCE)]);
        }
    }

    to(state, D3D12_RESOURCE_STATE_COPY_DEST);
    // SAFETY: an open list; the back buffer is a copy destination of the drawn picture's size.
    unsafe { list.CopyTextureRegion(&texture_at(back), 0, 0, 0, &buffer_at(&d.buffer, d.footprint), None) };
    if let Some(bar) = &bar {
        let [bx, by, bw, bh] = d.bar_place;
        // SAFETY: as above; the bar's place lies inside the back buffer.
        unsafe { list.CopyTextureRegion(&texture_at(back), bx, by, 0, &buffer_at(bar, footprint(0, format, bw, bh)), None) };
    }
    if let (Some(([_, _, w, h], (px, py))), Some(pass)) = (moved, pass) {
        let from = buffer_at(&pass, footprint(0, format, w, h));
        let to = texture_at(back);
        // ponytail: one copy per run of text pixels (about a thousand a frame, on this screen only).
        for &(row, x0, x1) in runs.iter().flatten().filter(|&&(row, _, x1)| row < h && x1 <= w) {
            let src = D3D12_BOX { left: x0, top: row, front: 0, right: x1, bottom: row + 1, back: 1 };
            // SAFETY: as above; the run lies inside the pass buffer's footprint and its place inside the back buffer.
            unsafe { list.CopyTextureRegion(&to, px + x0, py + row, 0, &from, Some(&src)) };
        }
        buffers.push(pass);
    }
    Some(Held { _buffers: buffers, _probe: probe })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_logo_decodes() {
        let logo = decode_png(LOGO_PNG).expect("the logo decodes");
        assert_eq!((logo.width, logo.height), (1600, 400));
        assert_eq!(logo.rgba[3], 0, "the corner is clear");
        assert!(logo.rgba.chunks(4).any(|p| p[3] == 255), "some of it is opaque");
    }

    const W: u32 = 100;

    fn screen(fill: [u8; 3], prompts: bool) -> (Vec<[u8; 3]>, Vec<[u8; 3]>) {
        let rows = vec![fill; (W * ROWS) as usize];
        let mut strip = vec![fill; (W * 20) as usize];
        if prompts {
            for y in 10..14 {
                for x in 70..90 {
                    strip[(y * W + x) as usize] = [249, 249, 249];
                }
            }
        }
        (rows, strip)
    }

    #[test]
    fn screens_are_told_apart() {
        let (rows, strip) = screen(KEY, true);
        assert_eq!(classify(&rows, &strip, W, 80), Screen::Flat(Some([67, 87, 26, 10])));
        let (rows, strip) = screen(KEY, false);
        assert_eq!(classify(&rows, &strip, W, 80), Screen::Flat(None));
        let (rows, strip) = screen([0; 3], false);
        assert_eq!(classify(&rows, &strip, W, 80), Screen::Black);
        let (rows, strip) = screen([0; 3], true);
        assert_eq!(classify(&rows, &strip, W, 80), Screen::Other, "text on black is another screen");
        let (rows, strip) = screen([120, 160, 200], false);
        assert_eq!(classify(&rows, &strip, W, 80), Screen::Other);
    }

    #[test]
    fn only_the_text_is_copied() {
        let (_, strip) = screen(KEY, true);
        let runs = runs(&strip, W, 80, [67, 87, 26, 10]);
        assert_eq!(runs, vec![(3, 3, 23), (4, 3, 23), (5, 3, 23), (6, 3, 23)]);
    }

    #[test]
    fn the_prompts_go_under_the_logo() {
        let logo = logo_place(3840, 2160, (1600, 400));
        assert_eq!(logo, [1113, 663, 1613, 403]);
        assert_eq!(prompts_place(3840, 2160, logo, (500, 60)), Some((1670, 1141)));
        assert_eq!(prompts_place(3840, 2160, logo, (5000, 60)), None);
        assert_eq!(bar_place(3840, 2160, logo), [1517, 1141, 806, 12]);
    }

    #[test]
    fn the_bar_has_round_ends() {
        let (w, h) = (806, 12);
        let at = |p: &Picture, x: u32, y: u32| p.pixels[(y * w + x) as usize];
        let empty = bar_picture(w, h, 0);
        assert_eq!(at(&empty, 0, 0), [0; 3], "the corner is clear");
        assert_eq!(at(&empty, w - 1, h - 1), [0; 3]);
        assert_eq!(at(&empty, w / 2, h / 2), BAR_TRACK, "the middle is the track");
        assert!(at(&empty, 0, 3)[0] > 0 && at(&empty, 0, 3)[0] < BAR_TRACK[0], "the end is smoothed");
        let first = bar_picture(w, h, 1);
        assert_eq!(at(&first, h / 2, h / 2), BAR_FILL, "one pixel made shows a round dot");
        assert_eq!(at(&first, h + 2, h / 2), BAR_TRACK);
        let half = bar_picture(w, h, w / 2);
        assert_eq!(at(&half, w / 4, h / 2), BAR_FILL);
        assert_eq!(at(&half, w / 2 - 1, 0), BAR_TRACK, "the fill's end is round: its corner shows the track");
        assert!(at(&half, w / 2 - 1, h / 2)[0] > BAR_TRACK[0], "the fill reaches its end in the middle");
        assert_eq!(at(&half, w / 2 + 10, h / 2), BAR_TRACK);
        let full = bar_picture(w, h, w);
        assert_eq!(at(&full, w - h / 2, h / 2), BAR_FILL);
        assert_eq!(at(&full, w - 1, 0), [0; 3], "the full bar keeps its round end");
    }
}
