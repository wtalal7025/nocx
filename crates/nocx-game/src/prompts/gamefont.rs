//! The title's own lettering for the key caps' labels: the bold art-deco
//! face of its font library, a movie of `DefineFont3` tags the store hands
//! over before the icon movie (Series 1.0.2.1). The layout and the face
//! names follow PengVIn's RICO (GPL-3). Kept once, in memory.
//!
//! The arrows and the signs of Enter and Backspace are drawn here, since the
//! title's face may lack them and the host's fallback face under Wine is a
//! serif one.

use std::collections::HashMap;
use std::sync::OnceLock;

use nocx_formats::gfx::{Contour, Edge};

use super::{EmPoint, Glyph};

const DEFINE_FONT_3: u16 = 75;
const END: u16 = 0;
/// The face the labels are drawn with.
const FACE: &str = "gta_art_deco_bold";
/// Its narrow cut, for words.
const NARROW_FACE: &str = "gta_art_deco_condensed_bold";
/// A `DefineFont3` em: 1024 units of 20 twips.
const EM_UNITS: f64 = 20480.0;
/// The most a font tag's glyph count is believed.
const MOST_GLYPHS: usize = 4096;

struct Faces {
    bold: HashMap<char, Glyph>,
    narrow: HashMap<char, Glyph>,
}

static FONT: OnceLock<Faces> = OnceLock::new();

/// The title's glyph for `character`, once its font library was seen.
#[cfg_attr(not(windows), allow(dead_code))]
pub(super) fn glyph(character: char) -> Option<Glyph> {
    FONT.get()?.bold.get(&character).cloned()
}

/// The narrow cut's glyph for `character`, for words; `None` before the
/// font library was seen or when the title has no narrow cut.
pub(super) fn narrow(character: char) -> Option<Glyph> {
    FONT.get()?.narrow.get(&character).cloned()
}

/// Whether the title's face is kept.
#[cfg_attr(not(windows), allow(dead_code))]
pub(super) fn taken() -> bool {
    FONT.get().is_some()
}

/// Keeps the title's face when `movie` is its font library: the face's
/// name and glyph count when this call kept it.
#[cfg_attr(not(windows), allow(dead_code))]
pub(super) fn take(movie: &[u8]) -> Option<(&'static str, usize)> {
    if FONT.get().is_some() {
        return None;
    }
    let bold = read(movie, FACE)?;
    let narrow = read(movie, NARROW_FACE).unwrap_or_default();
    let count = bold.len() + narrow.len();
    FONT.set(Faces { bold, narrow }).is_ok().then_some((FACE, count))
}

fn u16_at(b: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(*b.get(at..)?.first_chunk()?))
}

fn u32_at(b: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(*b.get(at..)?.first_chunk()?))
}

/// The glyphs of the `DefineFont3` named `face` in `movie`.
fn read(movie: &[u8], face: &str) -> Option<HashMap<char, Glyph>> {
    if movie.get(..3)? != b"GFX" && movie.get(..3)? != b"FWS" {
        return None;
    }
    let bits = usize::from(movie.get(8)? >> 3);
    let mut at = 8 + (5 + 4 * bits).div_ceil(8) + 4;
    while at + 2 <= movie.len() {
        let head = u16_at(movie, at)?;
        let code = head >> 6;
        let (body, len) = if head & 0x3F == 0x3F {
            (at + 6, usize::try_from(u32_at(movie, at + 2)?).ok()?)
        } else {
            (at + 2, usize::from(head & 0x3F))
        };
        let end = body.checked_add(len)?;
        if end > movie.len() || code == END {
            return None;
        }
        if code == DEFINE_FONT_3 {
            let tag = movie.get(body..end)?;
            let name_len = usize::from(*tag.get(4)?);
            let name = std::str::from_utf8(tag.get(5..5 + name_len)?).ok()?.trim_end_matches('\0');
            if name == face {
                return font(tag);
            }
        }
        at = end;
    }
    None
}

fn font(tag: &[u8]) -> Option<HashMap<char, Glyph>> {
    let flags = *tag.get(2)?;
    let name_len = usize::from(*tag.get(4)?);
    let mut at = 5 + name_len;
    let count = usize::from(u16_at(tag, at)?);
    if count == 0 || count > MOST_GLYPHS {
        return None;
    }
    at += 2;
    let table = at;
    let wide_offsets = flags & 0x08 != 0;
    let wide_codes = flags & 0x04 != 0;
    let offset = |i: usize| -> Option<usize> {
        if wide_offsets {
            usize::try_from(u32_at(tag, table + 4 * i)?).ok()
        } else {
            Some(usize::from(u16_at(tag, table + 2 * i)?))
        }
    };
    let code_table = table + offset(count)?;
    let layout = code_table + count * if wide_codes { 2 } else { 1 };
    let mut glyphs = HashMap::with_capacity(count);
    for i in 0..count {
        let code = if wide_codes {
            u32::from(u16_at(tag, code_table + 2 * i)?)
        } else {
            u32::from(*tag.get(code_table + i)?)
        };
        // Without a layout, a plain advance of 0.6 em.
        let advance = if flags & 0x80 != 0 {
            f64::from(u16_at(tag, layout + 6 + 2 * i)?.cast_signed())
        } else {
            EM_UNITS * 0.6
        };
        let Some(character) = char::from_u32(code) else {
            continue;
        };
        let contours: Vec<Contour<EmPoint>> = shape(tag, table + offset(i)?)?
            .iter()
            .map(|c| c.map(|[x, y]| [x / EM_UNITS, -y / EM_UNITS]))
            .collect();
        glyphs.insert(
            character,
            Glyph {
                contours: clockwise(contours),
                advance_ems: advance / EM_UNITS,
            },
        );
    }
    Some(glyphs)
}

/// Twice the signed area of `contour`'s polygon of end points; negative when
/// it runs clockwise with y up.
fn area(contour: &Contour<EmPoint>) -> f64 {
    let points: Vec<EmPoint> = std::iter::once(contour.start)
        .chain(contour.edges.iter().map(|e| e.points()[1]))
        .collect();
    points
        .iter()
        .zip(points.iter().cycle().skip(1))
        .map(|(a, b)| a[0] * b[1] - b[0] * a[1])
        .sum()
}

fn reversed(contour: &Contour<EmPoint>) -> Contour<EmPoint> {
    let mut ends = vec![contour.start];
    ends.extend(contour.edges.iter().map(|e| e.points()[1]));
    let start = *ends.last().unwrap_or(&contour.start);
    let edges = contour
        .edges
        .iter()
        .enumerate()
        .rev()
        .map(|(i, edge)| match *edge {
            Edge::Line(_) => Edge::Line(ends[i]),
            Edge::Curve { control, .. } => Edge::Curve { control, to: ends[i] },
        })
        .collect();
    Contour { start, edges }
}

/// `contours` with the largest running clockwise, the rest turned with it.
fn clockwise(contours: Vec<Contour<EmPoint>>) -> Vec<Contour<EmPoint>> {
    let largest = contours
        .iter()
        .map(area)
        .fold(0.0_f64, |best, a| if a.abs() > best.abs() { a } else { best });
    if largest > 0.0 {
        contours.iter().map(reversed).collect()
    } else {
        contours
    }
}

struct BitReader<'a> {
    bytes: &'a [u8],
    bit: usize,
}

impl BitReader<'_> {
    fn unsigned(&mut self, count: u32) -> Option<u32> {
        let mut value = 0u32;
        for _ in 0..count {
            let byte = *self.bytes.get(self.bit / 8)?;
            value = (value << 1) | u32::from((byte >> (7 - self.bit % 8)) & 1);
            self.bit += 1;
        }
        Some(value)
    }

    fn signed(&mut self, count: u32) -> Option<i32> {
        let value = i64::from(self.unsigned(count)?);
        let value = if count > 0 && value & (1 << (count - 1)) != 0 { value - (1i64 << count) } else { value };
        i32::try_from(value).ok()
    }
}

/// A glyph's `SHAPE` record as contours, in font units with y down.
fn shape(tag: &[u8], at: usize) -> Option<Vec<Contour<[f64; 2]>>> {
    let mut bits = BitReader { bytes: tag.get(at..)?, bit: 0 };
    let fill_bits = bits.unsigned(4)?;
    let line_bits = bits.unsigned(4)?;
    let mut contours: Vec<Contour<[f64; 2]>> = Vec::new();
    let (mut x, mut y) = (0i32, 0i32);
    let point = |x: i32, y: i32| [f64::from(x), f64::from(y)];
    loop {
        if bits.unsigned(1)? == 0 {
            let flags = bits.unsigned(5)?;
            if flags == 0 {
                break;
            }
            if flags & 1 != 0 {
                let n = bits.unsigned(5)?;
                x = bits.signed(n)?;
                y = bits.signed(n)?;
                contours.push(Contour { start: point(x, y), edges: Vec::new() });
            }
            if flags & 2 != 0 {
                bits.unsigned(fill_bits)?;
            }
            if flags & 4 != 0 {
                bits.unsigned(fill_bits)?;
            }
            if flags & 8 != 0 {
                bits.unsigned(line_bits)?;
            }
            if flags & 16 != 0 {
                return None;
            }
            continue;
        }
        if contours.is_empty() {
            contours.push(Contour { start: point(x, y), edges: Vec::new() });
        }
        let current = contours.last_mut()?;
        let straight = bits.unsigned(1)? == 1;
        let n = bits.unsigned(4)? + 2;
        if straight {
            let (dx, dy) = if bits.unsigned(1)? == 1 {
                (bits.signed(n)?, bits.signed(n)?)
            } else if bits.unsigned(1)? == 1 {
                (0, bits.signed(n)?)
            } else {
                (bits.signed(n)?, 0)
            };
            x += dx;
            y += dy;
            current.edges.push(Edge::Line(point(x, y)));
        } else {
            let (cx, cy) = (x + bits.signed(n)?, y + bits.signed(n)?);
            x = cx + bits.signed(n)?;
            y = cy + bits.signed(n)?;
            current.edges.push(Edge::Curve { control: point(cx, cy), to: point(x, y) });
        }
    }
    for c in &mut contours {
        if !c.edges.is_empty() && c.edges.last().map(|e| e.points()[1]) != Some(c.start) {
            c.edges.push(Edge::Line(c.start));
        }
    }
    contours.retain(|c| c.edges.len() >= 2);
    Some(contours)
}

/// A closed polygon of straight edges.
fn polygon(points: &[EmPoint]) -> Contour<EmPoint> {
    Contour {
        start: points[0],
        edges: points[1..].iter().chain(&points[..1]).map(|&p| Edge::Line(p)).collect(),
    }
}

/// The right arrow, clockwise with y up, about a cap height of 0.72 em.
const RIGHT: [EmPoint; 7] =
    [[0.06, 0.42], [0.46, 0.42], [0.46, 0.64], [0.82, 0.36], [0.46, 0.08], [0.46, 0.30], [0.06, 0.30]];
const ARROW_CENTRE: EmPoint = [0.44, 0.36];

/// Our own outline for the arrows and the signs of Enter and Backspace.
pub(super) fn sign(character: char) -> Option<Glyph> {
    // Quarter turns about the arrow's centre keep it clockwise.
    let turned = |quarters: u8| {
        let [cx, cy] = ARROW_CENTRE;
        let points: Vec<EmPoint> = RIGHT
            .iter()
            .map(|&[x, y]| {
                let (dx, dy) = (x - cx, y - cy);
                let (dx, dy) = match quarters % 4 {
                    0 => (dx, dy),
                    1 => (-dy, dx),
                    2 => (-dx, -dy),
                    _ => (dy, -dx),
                };
                [cx + dx, cy + dy]
            })
            .collect();
        vec![polygon(&points)]
    };
    let (contours, advance_ems) = match character {
        '\u{2192}' => (turned(0), 0.88),
        '\u{2191}' => (turned(1), 0.88),
        '\u{2190}' => (turned(2), 0.88),
        '\u{2193}' => (turned(3), 0.88),
        '\u{21B5}' => (
            vec![polygon(&[
                [0.62, 0.72],
                [0.76, 0.72],
                [0.76, 0.23],
                [0.33, 0.23],
                [0.33, 0.06],
                [0.06, 0.30],
                [0.33, 0.54],
                [0.33, 0.37],
                [0.62, 0.37],
            ])],
            0.84,
        ),
        '\u{232B}' => (
            vec![
                polygon(&[[0.32, 0.66], [0.94, 0.66], [0.94, 0.06], [0.32, 0.06], [0.04, 0.36]]),
                // The hole, the other way round.
                polygon(&[[0.36, 0.55], [0.18, 0.36], [0.36, 0.17], [0.83, 0.17], [0.83, 0.55]]),
            ],
            1.0,
        ),
        _ => return None,
    };
    Some(Glyph { contours, advance_ems })
}

#[cfg(test)]
mod tests {
    use super::{EM_UNITS, area, clockwise, read, reversed, sign};
    use nocx_formats::gfx::{Contour, Edge};

    /// A `DefineFont3` tag named `name` with one glyph for 'H': a square of
    /// half an em drawn counter-clockwise in y-down units, with a layout.
    fn font_movie(name: &str) -> Vec<u8> {
        // SHAPE: fill bits 1, line bits 0; move to (0, 0); four lines of
        // 10240 units (15 bits signed, so 13 + 2 bits).
        let mut bits: Vec<bool> = Vec::new();
        let mut put = |value: i64, count: u32| {
            for i in (0..count).rev() {
                bits.push((value >> i) & 1 == 1);
            }
        };
        put(1, 4);
        put(0, 4);
        // Style change: move only.
        put(0, 1);
        put(0b00001, 5);
        put(1, 5);
        put(0, 1);
        put(0, 1);
        let half = i64::from(10240u16);
        for (dx, dy) in [(half, 0), (0, -half), (-half, 0), (0, half)] {
            put(1, 1); // edge
            put(1, 1); // straight
            put(13, 4); // n = 15
            if dx != 0 {
                put(0, 1);
                put(0, 1);
                put(dx & 0x7FFF, 15);
            } else {
                put(0, 1);
                put(1, 1);
                put(dy & 0x7FFF, 15);
            }
        }
        put(0, 6); // end
        let mut shape = vec![0u8; bits.len().div_ceil(8)];
        for (i, &bit) in bits.iter().enumerate() {
            if bit {
                shape[i / 8] |= 0x80 >> (i % 8);
            }
        }
        let mut tag = vec![1, 0, 0x80, 0, u8::try_from(name.len()).unwrap()];
        tag.extend(name.as_bytes());
        tag.extend(1u16.to_le_bytes());
        // Offsets of glyph 0 and of the code table, 16-bit.
        tag.extend(4u16.to_le_bytes());
        tag.extend(u16::try_from(4 + shape.len()).unwrap().to_le_bytes());
        tag.extend(&shape);
        tag.push(b'H');
        // Layout: ascent, descent, leading, then the advances.
        tag.extend([0u8; 6]);
        tag.extend(12288u16.to_le_bytes());
        let mut movie = b"GFX\x0a".to_vec();
        movie.extend([0u8; 4]);
        // An empty frame rect (5 bits of 0), then rate and count.
        movie.extend([0u8, 0, 0, 0, 0]);
        movie.extend(u16::to_le_bytes((75 << 6) | 0x3F));
        movie.extend(u32::try_from(tag.len()).unwrap().to_le_bytes());
        movie.extend(&tag);
        movie.extend([0, 0]);
        let len = u32::try_from(movie.len()).unwrap();
        movie[4..8].copy_from_slice(&len.to_le_bytes());
        movie
    }

    #[test]
    fn the_title_face_is_read_in_ems_clockwise_with_y_up() {
        let movie = font_movie("gta_art_deco_bold");
        let glyphs = read(&movie, "gta_art_deco_bold").expect("the face");
        let h = &glyphs[&'H'];
        assert!((h.advance_ems - 12288.0 / EM_UNITS).abs() < 1e-9);
        assert_eq!(h.contours.len(), 1);
        assert!(area(&h.contours[0]) < 0.0, "clockwise");
        for [x, y] in h.contours[0].points() {
            assert!((-1e-9..=0.5 + 1e-9).contains(&x), "x {x}");
            assert!((-1e-9..=0.5 + 1e-9).contains(&y), "y up: {y}");
        }
        assert!(read(&movie, "another").is_none());
    }

    #[test]
    fn a_reversed_contour_runs_the_other_way_through_the_same_curve() {
        let contour = Contour {
            start: [0.0, 0.0],
            edges: vec![
                Edge::Line([1.0, 0.0]),
                Edge::Curve { control: [1.0, 1.0], to: [0.0, 1.0] },
                Edge::Line([0.0, 0.0]),
            ],
        };
        let back = reversed(&contour);
        assert_eq!(back.start, [0.0, 0.0]);
        assert_eq!(
            back.edges,
            vec![
                Edge::Line([0.0, 1.0]),
                Edge::Curve { control: [1.0, 1.0], to: [1.0, 0.0] },
                Edge::Line([0.0, 0.0]),
            ]
        );
        assert!((area(&back) + area(&contour)).abs() < 1e-12);
        assert!(area(&clockwise(vec![contour])[0]) < 0.0);
    }

    #[test]
    fn our_signs_run_clockwise_with_holes_the_other_way() {
        for character in ['\u{2190}', '\u{2191}', '\u{2192}', '\u{2193}', '\u{21B5}', '\u{232B}'] {
            let glyph = sign(character).expect("a sign");
            assert!(area(&glyph.contours[0]) < 0.0, "{character} outer");
            for hole in &glyph.contours[1..] {
                assert!(area(hole) > 0.0, "{character} hole");
            }
            for [x, y] in glyph.contours.iter().flat_map(Contour::points) {
                assert!((-0.05..=glyph.advance_ems + 0.05).contains(&x), "{character} x {x}");
                assert!((-0.05..=0.85).contains(&y), "{character} y {y}");
            }
        }
        assert!(sign('A').is_none());
    }
}
