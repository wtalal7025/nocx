//! Scaleform GFx movies: the `GFX` container around a SWF tag stream.
//!
//! Reads an uncompressed movie's shapes, sprites, placements and class
//! names, writes solid vector shapes, and builds a copy of a movie with some
//! of its shapes replaced. It does not read compressed (`CFX`) movies, and it
//! does not interpret scripts, fonts, bitmaps or placement matrices.

use std::collections::HashMap;
use std::ops::Range;

/// Tag codes of the SWF tag stream.
const END: u16 = 0;
const SHOW_FRAME: u16 = 1;
const PLACE_OBJECT: u16 = 4;
const REMOVE_OBJECT: u16 = 5;
const DEFINE_BUTTON: u16 = 7;
const DEFINE_BUTTON_2: u16 = 34;
const PLACE_OBJECT_2: u16 = 26;
const REMOVE_OBJECT_2: u16 = 28;
const DEFINE_SHAPE_3: u16 = 32;
const DEFINE_SPRITE: u16 = 39;
const PLACE_OBJECT_3: u16 = 70;
const SYMBOL_CLASS: u16 = 76;
const EXPORT_ASSETS: u16 = 56;
const DO_ABC: u16 = 82;

/// A tag header's length field when the real length follows as a `u32`.
const LONG_TAG: u16 = 0x3F;
/// `PlaceObject2` flags: the placement changes the character at its depth,
/// and it names a character.
const PLACE_MOVES: u8 = 1;
const PLACE_NAMES_CHARACTER: u8 = 2;
/// A `PlaceObject2` flag: the placed character is a mask over deeper ones.
const PLACE_CLIPS: u8 = 0x40;
/// Style change flags of a shape record.
const MOVE_TO: u32 = 0b00001;
const FILL_STYLE_0: u32 = 0b00010;
const LINE_STYLE: u32 = 0b01000;
/// The bytes of a movie's header: `GFX`, a version and the movie's length.
pub const HEADER_BYTES: usize = 8;
/// The widest signed field a shape's bounds or a move can have, bits.
const WIDEST_FIELD_BITS: u32 = 31;
/// The widest signed delta an edge can have, bits (a 4-bit count plus 2).
const WIDEST_EDGE_BITS: u32 = 17;

/// A position in twips (a twentieth of a pixel), y down.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Point {
    pub x: i32,
    pub y: i32,
}

/// One edge of a contour, from where the previous one ended, in points of
/// some kind `P` (twips for a shape).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Edge<P = Point> {
    Line(P),
    /// A quadratic curve.
    Curve {
        control: P,
        to: P,
    },
}

impl<P: Copy> Edge<P> {
    /// The edge's control and end; a line's control is its end.
    pub fn points(self) -> [P; 2] {
        match self {
            Self::Line(to) => [to, to],
            Self::Curve { control, to } => [control, to],
        }
    }

    /// The same edge with every point moved by `place`.
    pub fn map<Q>(self, place: impl Fn(P) -> Q) -> Edge<Q> {
        match self {
            Self::Line(to) => Edge::Line(place(to)),
            Self::Curve { control, to } => Edge::Curve {
                control: place(control),
                to: place(to),
            },
        }
    }
}

/// One closed outline, in points of some kind `P` (twips for a shape).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Contour<P = Point> {
    pub start: P,
    pub edges: Vec<Edge<P>>,
}

impl<P: Copy> Contour<P> {
    /// Its start, then each edge's control and end.
    pub fn points(&self) -> impl Iterator<Item = P> + '_ {
        std::iter::once(self.start).chain(self.edges.iter().flat_map(|edge| edge.points()))
    }

    /// The same outline with every point moved by `place`.
    pub fn map<Q>(&self, place: impl Fn(P) -> Q) -> Contour<Q> {
        Contour {
            start: place(self.start),
            edges: self.edges.iter().map(|edge| edge.map(&place)).collect(),
        }
    }

    /// Whether its last edge ends where it starts.
    fn closed(&self) -> bool
    where
        P: PartialEq,
    {
        self.edges
            .last()
            .is_some_and(|edge| edge.points()[1] == self.start)
    }
}

/// The body of a `DefineShape3` tag, made by [`shape`]. It carries the id
/// of the shape it defines.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ShapeBody {
    id: u16,
    bytes: Vec<u8>,
}

/// What one placement tag does at its depth.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Change {
    /// A character placed at a free depth.
    Place(u16),
    /// A character placed at a free depth as a mask over deeper ones.
    Mask(u16),
    /// The character at the depth replaced by this one.
    Replace(u16),
    /// The character at the depth moved or recoloured.
    Modify,
    /// The character at the depth removed.
    Remove,
    /// A placement this module does not read (`PlaceObject3`).
    Unread,
}

/// A depth of a timeline: deeper characters are drawn first.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Depth(pub u16);

/// One placement tag of a timeline.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Placement {
    /// The frame it is in, counted from 0.
    pub frame: u16,
    pub depth: Depth,
    pub change: Change,
}

/// A sprite and its own timeline.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Sprite {
    pub id: u16,
    pub placements: Vec<Placement>,
}

/// One tag of a tag stream: its code, where its header starts and its body.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Tag {
    code: u16,
    start: usize,
    body: Range<usize>,
}

fn u16_at(bytes: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(*bytes.get(at..)?.first_chunk()?))
}

fn u32_at(bytes: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(*bytes.get(at..)?.first_chunk()?))
}

/// The tags in `range` of `bytes`, up to and including the first end tag.
/// `None` when a tag runs past the range.
fn tags(bytes: &[u8], range: Range<usize>) -> Option<Vec<Tag>> {
    let mut found = Vec::new();
    let mut at = range.start;
    while at < range.end {
        let head = u16_at(bytes, at)?;
        let code = head >> 6;
        let (body, len) = match head & LONG_TAG {
            LONG_TAG => (
                at.checked_add(6)?,
                usize::try_from(u32_at(bytes, at.checked_add(2)?)?).ok()?,
            ),
            short => (at.checked_add(2)?, usize::from(short)),
        };
        let end = body.checked_add(len).filter(|&end| end <= range.end)?;
        found.push(Tag {
            code,
            start: at,
            body: body..end,
        });
        if code == END {
            break;
        }
        at = end;
    }
    Some(found)
}

/// The placements among `tags` of `bytes`, frame by frame. `None` when a
/// placement's body is too short for its fields.
fn placements(bytes: &[u8], tags: &[Tag]) -> Option<Vec<Placement>> {
    let mut found = Vec::new();
    let mut frame = 0u16;
    for tag in tags {
        let body = bytes.get(tag.body.clone())?;
        let (depth, change) = match tag.code {
            SHOW_FRAME => {
                frame = frame.saturating_add(1);
                continue;
            }
            // A character, then a depth.
            PLACE_OBJECT => (u16_at(body, 2)?, Change::Place(u16_at(body, 0)?)),
            // Flags, a depth, then the character when the flags name one.
            PLACE_OBJECT_2 => {
                let flags = *body.first()?;
                let moves = flags & PLACE_MOVES != 0;
                let change = match (moves, flags & PLACE_NAMES_CHARACTER != 0) {
                    (false, true) if flags & PLACE_CLIPS != 0 => Change::Mask(u16_at(body, 3)?),
                    (false, true) => Change::Place(u16_at(body, 3)?),
                    (true, true) => Change::Replace(u16_at(body, 3)?),
                    (_, false) => Change::Modify,
                };
                (u16_at(body, 1)?, change)
            }
            // Two bytes of flags, then a depth.
            PLACE_OBJECT_3 => (u16_at(body, 2)?, Change::Unread),
            // A character, then a depth; or the depth alone.
            REMOVE_OBJECT => (u16_at(body, 2)?, Change::Remove),
            REMOVE_OBJECT_2 => (u16_at(body, 0)?, Change::Remove),
            _ => continue,
        };
        found.push(Placement {
            frame,
            depth: Depth(depth),
            change,
        });
    }
    Some(found)
}

/// Whether `header` starts an uncompressed movie `len` bytes long.
#[must_use]
pub fn names_movie(header: &[u8; HEADER_BYTES], len: usize) -> bool {
    let [b'G', b'F', b'X', _, length @ ..] = *header else {
        return false;
    };
    usize::try_from(u32::from_le_bytes(length)).is_ok_and(|length| length == len)
}

/// An uncompressed movie with its top-level tags listed.
pub struct Movie<'a> {
    bytes: &'a [u8],
    /// Where the first tag starts, after the header.
    first: usize,
    tags: Vec<Tag>,
    /// How many `DefineShape3` tags define each shape id.
    shape_counts: HashMap<u16, usize>,
}

impl<'a> Movie<'a> {
    /// Lists the tags of `bytes`. `None` when they are not an uncompressed
    /// movie, the length in the header is not theirs, or a tag runs past
    /// the end.
    #[must_use]
    pub fn parse(bytes: &'a [u8]) -> Option<Self> {
        if !names_movie(bytes.first_chunk()?, bytes.len()) {
            return None;
        }
        // The frame rectangle: a 5-bit field width, then four fields; the
        // frame rate and the frame count follow it.
        let field_bits = usize::from(bytes.get(8)? >> 3);
        let first = 8 + (5 + 4 * field_bits).div_ceil(8) + 4;
        let tags = tags(bytes, first..bytes.len())?;
        let mut shape_counts = HashMap::new();
        let shapes = tags.iter().filter(|tag| tag.code == DEFINE_SHAPE_3);
        for id in shapes.filter_map(|tag| u16_at(bytes.get(tag.body.clone())?, 0)) {
            *shape_counts.entry(id).or_insert(0) += 1;
        }
        Some(Self {
            bytes,
            first,
            tags,
            shape_counts,
        })
    }

    fn bodies(&self, code: u16) -> impl Iterator<Item = &'a [u8]> {
        let bytes = self.bytes;
        self.tags
            .iter()
            .filter(move |tag| tag.code == code)
            .filter_map(move |tag| bytes.get(tag.body.clone()))
    }

    /// How many `DefineShape3` tags define each shape id.
    #[must_use]
    pub fn shape_counts(&self) -> &HashMap<u16, usize> {
        &self.shape_counts
    }

    /// The bounds and the first fill of the shape `id`, when one
    /// `DefineShape3` defines it and its fields can be read.
    #[must_use]
    pub fn shape_look(&self, id: u16) -> Option<ShapeLook> {
        if self.shape_counts.get(&id) != Some(&1) {
            return None;
        }
        let body = self
            .bodies(DEFINE_SHAPE_3)
            .find(|body| u16_at(body, 0) == Some(id))?;
        look(body.get(2..)?)
    }

    /// Whether the movie defines buttons, whose records place characters
    /// this module does not read.
    #[must_use]
    pub fn defines_buttons(&self) -> bool {
        self.tags
            .iter()
            .any(|tag| matches!(tag.code, DEFINE_BUTTON | DEFINE_BUTTON_2))
    }

    /// The placements of the movie's own timeline. `None` when one is too
    /// short for its fields.
    #[must_use]
    pub fn timeline(&self) -> Option<Vec<Placement>> {
        placements(self.bytes, &self.tags)
    }

    /// The movie's sprites: an id, a frame count, then tags of their own.
    /// `None` when a sprite's tags run past its body or a placement is too
    /// short.
    #[must_use]
    pub fn sprites(&self) -> Option<Vec<Sprite>> {
        self.bodies(DEFINE_SPRITE)
            .map(|body| {
                let own = tags(body, 4..body.len())?;
                Some(Sprite {
                    id: u16_at(body, 0)?,
                    placements: placements(body, &own)?,
                })
            })
            .collect()
    }

    /// The class name the movie gives each character it exports, without
    /// its NUL: a count, then a character id and a name each. `None` when a
    /// table is cut short.
    #[must_use]
    pub fn classes(&self) -> Option<Vec<(u16, &'a [u8])>> {
        let mut found = Vec::new();
        for body in self.bodies(SYMBOL_CLASS) {
            let mut rest = body.get(2..)?;
            for _ in 0..u16_at(body, 0)? {
                let id = u16_at(rest, 0)?;
                let named = rest.get(2..)?;
                let end = named.iter().position(|&byte| byte == 0)?;
                found.push((id, named.get(..end)?));
                rest = named.get(end + 1..)?;
            }
        }
        Some(found)
    }

    /// A copy of the movie in which each body replaces the shape it names,
    /// and every other tag is as it was. `None` when two bodies name one
    /// shape, or a body names no `DefineShape3` or more than one.
    #[must_use]
    pub fn replace_shapes(&self, bodies: &[ShapeBody]) -> Option<Vec<u8>> {
        let counts = &self.shape_counts;
        let mut by_id = HashMap::with_capacity(bodies.len());
        for body in bodies {
            if counts.get(&body.id) != Some(&1) || by_id.insert(body.id, body).is_some() {
                return None;
            }
        }
        let mut out = Vec::with_capacity(self.bytes.len());
        out.extend(self.bytes.get(..self.first)?);
        for tag in &self.tags {
            let id = (tag.code == DEFINE_SHAPE_3)
                .then(|| u16_at(self.bytes.get(tag.body.clone())?, 0))
                .flatten();
            match id.and_then(|id| by_id.get(&id)) {
                Some(body) => {
                    out.extend(((DEFINE_SHAPE_3 << 6) | LONG_TAG).to_le_bytes());
                    out.extend(u32::try_from(body.bytes.len()).ok()?.to_le_bytes());
                    out.extend(&body.bytes);
                }
                None => out.extend(self.bytes.get(tag.start..tag.body.end)?),
            }
        }
        let len = u32::try_from(out.len()).ok()?.to_le_bytes();
        out.get_mut(4..8)?.copy_from_slice(&len);
        Some(out)
    }

    /// Every character id the movie defines or exports.
    fn character_ids(&self) -> std::collections::HashSet<u16> {
        let mut ids: std::collections::HashSet<u16> = self.shape_counts.keys().copied().collect();
        for tag in &self.tags {
            if matches!(tag.code, DEFINE_SPRITE | DEFINE_BUTTON | DEFINE_BUTTON_2)
                && let Some(id) = self.bytes.get(tag.body.clone()).and_then(|b| u16_at(b, 0))
            {
                ids.insert(id);
            }
        }
        if let Some(classes) = self.classes() {
            ids.extend(classes.into_iter().map(|(id, _)| id));
        }
        ids
    }

    /// A copy of the movie that also exports each copy's sprite, drawn anew
    /// with fresh copies of the shapes it places, under the copy's class
    /// name (`package.Name`). A class table entry alone draws nothing, so
    /// each class is defined by a script block too ([`icon_classes_abc`]),
    /// as the title's icon movie defines its `Main_Button_N` ones. `None`
    /// when a sprite places anything but shapes defined once, when the
    /// movie has no class table or script, or when ids run out.
    #[must_use]
    pub fn with_copies(&self, copies: &[SpriteCopy]) -> Option<Vec<u8>> {
        if copies.is_empty() {
            return Some(self.bytes.to_vec());
        }
        let mut taken = self.character_ids();
        let mut next: u16 = 20_000;
        let mut fresh = || -> Option<u16> {
            while taken.contains(&next) {
                next = next.checked_add(1)?;
            }
            taken.insert(next);
            Some(next)
        };
        let sprite_bodies: HashMap<u16, &[u8]> = self.bodies(DEFINE_SPRITE).filter_map(|b| Some((u16_at(b, 0)?, b))).collect();
        let shape_bodies: HashMap<u16, &[u8]> = self.bodies(DEFINE_SHAPE_3).filter_map(|b| Some((u16_at(b, 0)?, b))).collect();
        let mut defined = Vec::new();
        let mut exported = Vec::new();
        for copy in copies {
            let body = sprite_bodies.get(&copy.sprite)?;
            let own = tags(body, 4..body.len())?;
            let mut renamed: HashMap<u16, u16> = HashMap::new();
            let mut sprite = Vec::with_capacity(body.len());
            let id = fresh()?;
            sprite.extend(id.to_le_bytes());
            sprite.extend(body.get(2..4)?);
            for tag in &own {
                let mut bytes = body.get(tag.start..tag.body.end)?.to_vec();
                let inner = tag.body.start - tag.start;
                match tag.code {
                    PLACE_OBJECT_2 if body.get(tag.body.start)? & PLACE_NAMES_CHARACTER != 0 => {
                        let character = u16_at(body, tag.body.start + 3)?;
                        if self.shape_counts.get(&character) != Some(&1) {
                            return None;
                        }
                        let new = match renamed.get(&character) {
                            Some(&new) => new,
                            None => {
                                let new = fresh()?;
                                let mut shape = shape_bodies.get(&character)?.to_vec();
                                shape.get_mut(..2)?.copy_from_slice(&new.to_le_bytes());
                                long_tag(DEFINE_SHAPE_3, &shape, &mut defined)?;
                                renamed.insert(character, new);
                                new
                            }
                        };
                        bytes.get_mut(inner + 3..inner + 5)?.copy_from_slice(&new.to_le_bytes());
                    }
                    PLACE_OBJECT | PLACE_OBJECT_3 => return None,
                    _ => {}
                }
                sprite.extend(bytes);
            }
            long_tag(DEFINE_SPRITE, &sprite, &mut defined)?;
            exported.push((id, copy.class.as_str()));
        }
        let grown = |body: &[u8]| -> Option<Vec<u8>> {
            let count = u16_at(body, 0)?.checked_add(u16::try_from(exported.len()).ok()?)?;
            let mut out = count.to_le_bytes().to_vec();
            out.extend(body.get(2..)?);
            for (id, class) in &exported {
                out.extend(id.to_le_bytes());
                out.extend(class.as_bytes());
                out.push(0);
            }
            Some(out)
        };
        let mut out = Vec::with_capacity(self.bytes.len() + defined.len() + 1024);
        out.extend(self.bytes.get(..self.first)?);
        let (mut defined_written, mut classes, mut scripts) = (false, 0, 0);
        for tag in &self.tags {
            let body = self.bytes.get(tag.body.clone())?;
            match tag.code {
                EXPORT_ASSETS | SYMBOL_CLASS => {
                    if !defined_written {
                        out.extend(&defined);
                        defined_written = true;
                    }
                    long_tag(tag.code, &grown(body)?, &mut out)?;
                    classes += usize::from(tag.code == SYMBOL_CLASS);
                }
                DO_ABC if scripts == 0 => {
                    out.extend(self.bytes.get(tag.start..tag.body.end)?);
                    let names: Vec<&str> = exported.iter().map(|(_, class)| *class).collect();
                    let mut block = 1u32.to_le_bytes().to_vec();
                    block.extend(b"nocx_icons\0");
                    block.extend(icon_classes_abc(&names)?);
                    long_tag(DO_ABC, &block, &mut out)?;
                    scripts += 1;
                }
                _ => out.extend(self.bytes.get(tag.start..tag.body.end)?),
            }
        }
        if classes == 0 || scripts == 0 {
            return None;
        }
        let len = u32::try_from(out.len()).ok()?.to_le_bytes();
        out.get_mut(4..8)?.copy_from_slice(&len);
        Some(out)
    }
}

/// A sprite of a movie to export once more, drawn anew, under `class`
/// ([`Movie::with_copies`]).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SpriteCopy {
    pub sprite: u16,
    pub class: String,
}

/// Writes a tag with a long header.
fn long_tag(code: u16, body: &[u8], out: &mut Vec<u8>) -> Option<()> {
    out.extend(((code << 6) | LONG_TAG).to_le_bytes());
    out.extend(u32::try_from(body.len()).ok()?.to_le_bytes());
    out.extend(body);
    Some(())
}

/// An ABC 46.16 block that defines each of `classes` (`package.Name`) as a
/// subclass of `mx.core.SpriteAsset`, each in a script of its own, as the
/// title's icon movie defines its `Main_Button_N` classes (Series 1.0.2.1;
/// the layout of PengVIn's RICO, GPL-3.0). `None` when a name has no package.
fn icon_classes_abc(classes: &[&str]) -> Option<Vec<u8>> {
    fn u30(out: &mut Vec<u8>, mut v: u32) {
        loop {
            let byte = (v & 0x7F) as u8;
            v >>= 7;
            if v == 0 {
                out.push(byte);
                return;
            }
            out.push(byte | 0x80);
        }
    }
    let n = u32::try_from(classes.len()).ok()?;
    let split: Vec<(&str, &str)> = classes.iter().map(|c| c.rsplit_once('.')).collect::<Option<_>>()?;
    // Strings 1 to 11, then each class's.
    let mut strings: Vec<String> = [
        "",
        "flash.events",
        "EventDispatcher",
        "flash.display",
        "DisplayObject",
        "InteractiveObject",
        "DisplayObjectContainer",
        "Sprite",
        "mx.core",
        "SpriteAsset",
        "Object",
    ]
    .iter()
    .map(|s| (*s).to_owned())
    .collect();
    let string = |s: &str, strings: &mut Vec<String>| -> u32 {
        if let Some(i) = strings.iter().position(|t| t == s) {
            return i as u32 + 1;
        }
        strings.push(s.to_owned());
        strings.len() as u32
    };
    // Package namespaces of "", flash.events, flash.display and mx.core.
    let mut namespaces: Vec<(u8, u32)> = vec![(0x16, 1), (0x16, 2), (0x16, 4), (0x16, 9)];
    // Object, then the superclass chain from EventDispatcher to SpriteAsset (7).
    let mut multinames: Vec<(u32, u32)> = vec![(1, 11), (2, 3), (3, 5), (3, 6), (3, 7), (3, 8), (4, 10)];
    let (mut class_mn, mut protected) = (Vec::new(), Vec::new());
    for (package, class) in &split {
        let package_name = string(package, &mut strings);
        namespaces.push((0x16, package_name));
        let package_ns = namespaces.len() as u32;
        let name = string(class, &mut strings);
        multinames.push((package_ns, name));
        class_mn.push(multinames.len() as u32);
        let full = string(&format!("{package}:{class}"), &mut strings);
        namespaces.push((0x18, full));
        protected.push(namespaces.len() as u32);
    }
    let mut out = Vec::new();
    out.extend(16u16.to_le_bytes());
    out.extend(46u16.to_le_bytes());
    // No integers, unsigned integers or doubles.
    u30(&mut out, 0);
    u30(&mut out, 0);
    u30(&mut out, 0);
    u30(&mut out, strings.len() as u32 + 1);
    for s in &strings {
        u30(&mut out, s.len() as u32);
        out.extend(s.as_bytes());
    }
    u30(&mut out, namespaces.len() as u32 + 1);
    for &(kind, name) in &namespaces {
        out.push(kind);
        u30(&mut out, name);
    }
    // No namespace sets.
    u30(&mut out, 0);
    u30(&mut out, multinames.len() as u32 + 1);
    for &(ns, name) in &multinames {
        out.push(0x07);
        u30(&mut out, ns);
        u30(&mut out, name);
    }
    // Three methods a class: its instance and class initialisers, its script's.
    u30(&mut out, 3 * n);
    for _ in 0..3 * n {
        out.extend([0, 0, 0, 0]);
    }
    // No metadata.
    u30(&mut out, 0);
    u30(&mut out, n);
    for i in 0..n as usize {
        u30(&mut out, class_mn[i]);
        u30(&mut out, 7);
        // Sealed, with a protected namespace.
        out.push(0x09);
        u30(&mut out, protected[i]);
        u30(&mut out, 0);
        u30(&mut out, 3 * i as u32);
        u30(&mut out, 0);
    }
    for i in 0..n {
        u30(&mut out, 3 * i + 1);
        u30(&mut out, 0);
    }
    u30(&mut out, n);
    for i in 0..n {
        u30(&mut out, 3 * i + 2);
        // One trait: the class, in slot 1.
        u30(&mut out, 1);
        u30(&mut out, class_mn[i as usize]);
        out.push(0x04);
        u30(&mut out, 1);
        u30(&mut out, i);
    }
    let body = |out: &mut Vec<u8>, method: u32, stack: u32, locals: u32, init: u32, max: u32, code: &[u8]| {
        u30(out, method);
        u30(out, stack);
        u30(out, locals);
        u30(out, init);
        u30(out, max);
        u30(out, code.len() as u32);
        out.extend(code);
        u30(out, 0);
        u30(out, 0);
    };
    u30(&mut out, 3 * n);
    for i in 0..n {
        // getlocal0, pushscope, getlocal0, constructsuper 0, returnvoid
        body(&mut out, 3 * i, 1, 1, 10, 11, &[0xd0, 0x30, 0xd0, 0x49, 0x00, 0x47]);
        // getlocal0, pushscope, returnvoid
        body(&mut out, 3 * i + 1, 1, 1, 9, 10, &[0xd0, 0x30, 0x47]);
        // The script: the superclasses' scopes pushed, newclass, popped, the class put in its slot.
        let mut code = vec![0xd0, 0x30, 0x5d];
        u30(&mut code, class_mn[i as usize]);
        for mn in 1..=7u32 {
            code.push(0x60);
            u30(&mut code, mn);
            code.push(0x30);
        }
        code.push(0x60);
        u30(&mut code, 7);
        code.push(0x58);
        u30(&mut code, i);
        code.extend([0x1d; 7]);
        code.push(0x68);
        u30(&mut code, class_mn[i as usize]);
        code.push(0x47);
        body(&mut out, 3 * i + 2, 2, 1, 1, 9, &code);
    }
    Some(out)
}

/// A defined shape seen from outside: its bounds in twips, and the colour
/// of its first fill style when that fill is solid.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ShapeLook {
    /// The left and top edges.
    pub low: Point,
    /// The right and bottom edges.
    pub high: Point,
    pub rgba: Option<[u8; 4]>,
}

/// A shape's look from the bytes after its id: the bounds (a 5-bit field
/// width, then x min, x max, y min, y max), then the fill styles (a count,
/// `0xFF` and a `u16` for a long one; a solid one is a type 0 and RGBA).
fn look(bytes: &[u8]) -> Option<ShapeLook> {
    let width = u32::from(*bytes.first()? >> 3);
    let field = |index: u32| -> Option<i32> {
        let start = 5 + index * width;
        let mut value = 0u32;
        for bit in start..start + width {
            let byte = *bytes.get(usize::try_from(bit / 8).ok()?)?;
            value = (value << 1) | u32::from((byte >> (7 - bit % 8)) & 1);
        }
        // Sign-extended from the field's top bit; a field of no bits is 0.
        let unused = 32 - width.max(1);
        Some((value << unused).cast_signed() >> unused)
    };
    let [left, right, top, bottom] = [field(0)?, field(1)?, field(2)?, field(3)?];
    let mut at = usize::try_from((5 + 4 * width).div_ceil(8)).ok()?;
    let count = match *bytes.get(at)? {
        0xFF => {
            at += 2;
            u16_at(bytes, at - 1)?
        }
        short => u16::from(short),
    };
    let rgba = match (count, bytes.get(at + 1)) {
        (1.., Some(0)) => Some(*bytes.get(at + 2..)?.first_chunk()?),
        _ => None,
    };
    Some(ShapeLook {
        low: Point { x: left, y: top },
        high: Point {
            x: right,
            y: bottom,
        },
        rgba,
    })
}

/// Bits written most significant first.
struct Bits {
    bytes: Vec<u8>,
    /// Bits still free in the last byte.
    free: u32,
}

impl Bits {
    fn put(&mut self, value: u32, count: u32) {
        for bit in (0..count).rev() {
            if self.free == 0 {
                self.bytes.push(0);
                self.free = 8;
            }
            self.free -= 1;
            if let Some(last) = self.bytes.last_mut() {
                *last |= u8::from((value >> bit) & 1 == 1) << self.free;
            }
        }
    }

    fn signed(&mut self, value: i32, count: u32) {
        self.put(value.cast_unsigned(), count);
    }
}

/// The bits a signed field needs to hold every value.
fn field_bits(values: &[i32]) -> u32 {
    values
        .iter()
        .map(|&value| 33 - (value ^ (value >> 31)).leading_zeros())
        .max()
        .unwrap_or(1)
}

fn delta(from: Point, to: Point) -> Option<[i32; 2]> {
    Some([to.x.checked_sub(from.x)?, to.y.checked_sub(from.y)?])
}

/// The outline a shape's edges are stroked with: `None` for no line at all.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Outline {
    /// The stroke's width in twips.
    pub width: i32,
    /// The stroke's colour.
    pub rgba: [u8; 4],
}

/// A `DefineShape3` body: `contours` filled with one solid colour, holes
/// running the other way to the outer contours. Every edge carries the
/// colour as fill style 0. With an [`Outline`], every edge is also stroked
/// with it as line style 0. `None` when a contour does not end where it
/// starts, or a coordinate does not fit the record's fields.
#[must_use]
pub fn shape(id: u16, rgba: [u8; 4], contours: &[Contour]) -> Option<ShapeBody> {
    outlined(id, rgba, contours, None)
}

/// [`shape`] with its edges also stroked by `outline`.
///
/// The stroke is centred on the contour, so it reaches `width / 2` beyond the
/// shape's bounds on every side. The bounds are grown to hold it, as the
/// reader that culls by bounds expects.
#[must_use]
pub fn outlined(
    id: u16,
    rgba: [u8; 4],
    contours: &[Contour],
    outline: Option<Outline>,
) -> Option<ShapeBody> {
    if !contours.iter().all(Contour::closed) {
        return None;
    }
    if let Some(stroke) = outline
        && stroke.width <= 0
    {
        return None;
    }
    // A stroke is centred on its edge, so the bounds grow by half its width.
    let reach = outline.map_or(0, |stroke| stroke.width / 2);
    let points = || contours.iter().flat_map(Contour::points);
    let bounds = [
        points().map(|p| p.x).min().unwrap_or(0).saturating_sub(reach),
        points().map(|p| p.x).max().unwrap_or(0).saturating_add(reach),
        points().map(|p| p.y).min().unwrap_or(0).saturating_sub(reach),
        points().map(|p| p.y).max().unwrap_or(0).saturating_add(reach),
    ];
    let mut bits = Bits {
        bytes: id.to_le_bytes().to_vec(),
        free: 0,
    };
    let count = field_bits(&bounds);
    if count > WIDEST_FIELD_BITS {
        return None;
    }
    bits.put(count, 5);
    for value in bounds {
        bits.signed(value, count);
    }
    // Byte-aligned from here: the fill styles, then the line styles, then
    // the field widths of the two style indices.
    bits.free = 0;
    // One fill style, solid: a type of 0 and its RGBA.
    bits.bytes.extend([1, 0]);
    bits.bytes.extend(rgba);
    // Then the line styles: none, or one solid stroke of a width in twips
    // and its RGBA (a `DefineShape3` line style is a `u16` and four bytes).
    match outline {
        Some(stroke) => {
            bits.bytes.push(1);
            bits.bytes.extend(u16::try_from(stroke.width).ok()?.to_le_bytes());
            bits.bytes.extend(stroke.rgba);
        }
        None => bits.bytes.push(0),
    }
    // One fill-index bit and one line-index bit when there is a line style.
    bits.bytes.push(if outline.is_some() { 0x11 } else { 0x10 });
    for (index, contour) in contours.iter().enumerate() {
        let first = index == 0;
        bits.put(0, 1);
        let mut flags = MOVE_TO;
        if first {
            flags |= FILL_STYLE_0;
            if outline.is_some() {
                flags |= LINE_STYLE;
            }
        }
        bits.put(flags, 5);
        let count = field_bits(&[contour.start.x, contour.start.y]);
        bits.put(count, 5);
        bits.signed(contour.start.x, count);
        bits.signed(contour.start.y, count);
        if first {
            // The fill index (fill 0), then the line index (line 0) only
            // when there is a line style to index.
            bits.put(1, 1);
            if outline.is_some() {
                bits.put(1, 1);
            }
        }
        let mut at = contour.start;
        for edge in &contour.edges {
            let (line, curve);
            let (straight, deltas, to): (bool, &[i32], Point) = match *edge {
                Edge::Line(to) => {
                    line = delta(at, to)?;
                    if line == [0, 0] {
                        continue;
                    }
                    (true, &line, to)
                }
                Edge::Curve { control, to } => {
                    let ([cx, cy], [x, y]) = (delta(at, control)?, delta(control, to)?);
                    curve = [cx, cy, x, y];
                    (false, &curve, to)
                }
            };
            let count = field_bits(deltas).max(2);
            if count > WIDEST_EDGE_BITS {
                return None;
            }
            // An edge record: straight or curved, the deltas' width less
            // two, and for a straight edge its general form (both deltas).
            bits.put(if straight { 0b11 } else { 0b10 }, 2);
            bits.put(count - 2, 4);
            if straight {
                bits.put(1, 1);
            }
            for &value in deltas {
                bits.signed(value, count);
            }
            at = to;
        }
    }
    // The end record: a non-edge record with no flags.
    bits.put(0, 6);
    Some(ShapeBody {
        id,
        bytes: bits.bytes,
    })
}

#[cfg(test)]
mod tests {
    use std::collections::HashMap;

    use super::{
        Change, Contour, DEFINE_SHAPE_3, DEFINE_SPRITE, Depth, END, Edge, Movie, PLACE_OBJECT_2,
        PLACE_OBJECT_3, Outline, Placement, Point, REMOVE_OBJECT_2, SHOW_FRAME, SYMBOL_CLASS,
        ShapeBody, Sprite, Tag, names_movie, outlined, shape, tags,
    };

    fn tag(code: u16, body: &[u8]) -> Vec<u8> {
        let mut bytes = ((code << 6) | u16::try_from(body.len()).unwrap())
            .to_le_bytes()
            .to_vec();
        bytes.extend(body);
        bytes
    }

    fn long_tag(code: u16, body: &[u8]) -> Vec<u8> {
        let mut bytes = ((code << 6) | 0x3F).to_le_bytes().to_vec();
        bytes.extend(u32::try_from(body.len()).unwrap().to_le_bytes());
        bytes.extend(body);
        bytes
    }

    /// A movie: the magic, a version, the length, a frame rectangle of
    /// 11-bit fields (7 bytes), a rate and a frame count, then the tags.
    fn movie(tags: &[Vec<u8>]) -> Vec<u8> {
        let mut bytes = b"GFX\x0b\0\0\0\0".to_vec();
        bytes.extend([11 << 3, 0, 0, 0, 0, 0, 0]);
        bytes.extend([0, 30, 1, 0]);
        bytes.extend(tags.concat());
        let len = u32::try_from(bytes.len()).unwrap().to_le_bytes();
        bytes[4..8].copy_from_slice(&len);
        bytes
    }

    fn body(id: u16, bytes: &[u8]) -> ShapeBody {
        ShapeBody {
            id,
            bytes: bytes.to_vec(),
        }
    }

    fn point(x: i32, y: i32) -> Point {
        Point { x, y }
    }

    fn lines(start: Point, to: &[Point]) -> Contour {
        Contour {
            start,
            edges: to.iter().map(|&to| Edge::Line(to)).collect(),
        }
    }

    /// The flags of each style change record of a written shape, decoded
    /// apart from the writer: after the id, the bounds (`bounds_bytes` of
    /// them) and 8 bytes of styles, records of one fill bit and no line
    /// bits.
    fn record_flags(body: &ShapeBody, bounds_bytes: usize) -> Vec<u32> {
        let bytes = &body.bytes;
        let mut at = (2 + bounds_bytes + 8) * 8;
        let mut take = |count: usize| {
            let mut value = 0;
            for _ in 0..count {
                value = (value << 1) | u32::from(bytes[at / 8] >> (7 - at % 8) & 1);
                at += 1;
            }
            value
        };
        let mut found = Vec::new();
        loop {
            if take(1) == 0 {
                let flags = take(5);
                if flags == 0 {
                    return found;
                }
                found.push(flags);
                if flags & 1 != 0 {
                    let width = take(5) as usize;
                    take(2 * width);
                }
                take(usize::from(flags & 2 != 0) + usize::from(flags & 4 != 0));
            } else if take(1) == 1 {
                let width = take(4) as usize + 2;
                let both = take(1) == 1;
                take(if both { 2 * width } else { 1 + width });
            } else {
                let width = take(4) as usize + 2;
                take(4 * width);
            }
        }
    }

    #[test]
    fn tags_with_short_and_long_headers_are_listed_up_to_the_end_tag() {
        let movie = movie(&[
            tag(DEFINE_SPRITE, &[1, 2, 3, 4]),
            long_tag(DEFINE_SHAPE_3, &[4, 5]),
            tag(END, &[]),
            tag(DEFINE_SPRITE, &[9]),
        ]);

        let parsed = Movie::parse(&movie).unwrap();

        // The first tag starts after 8 header bytes, 7 of the rectangle and 4
        // of the rate and the frame count.
        assert_eq!(parsed.first, 19);
        assert_eq!(
            parsed.tags,
            [
                Tag {
                    code: DEFINE_SPRITE,
                    start: 19,
                    body: 21..25
                },
                Tag {
                    code: DEFINE_SHAPE_3,
                    start: 25,
                    body: 31..33
                },
                Tag {
                    code: END,
                    start: 33,
                    body: 35..35
                },
            ]
        );
    }

    #[test]
    fn a_tag_past_its_range_is_refused() {
        let bytes = tag(DEFINE_SPRITE, &[1, 2, 3]);

        assert_eq!(tags(&bytes, 0..4), None);
        assert_eq!(tags(&bytes, 0..1), None);
        let huge = [0xFF, 0x09, 0xFF, 0xFF, 0xFF, 0xFF];
        assert_eq!(tags(&huge, 0..huge.len()), None);
    }

    #[test]
    fn bytes_that_are_no_movie_are_not_parsed() {
        let good = movie(&[tag(END, &[])]);
        let mut compressed = good.clone();
        compressed[..3].copy_from_slice(b"CFX");
        let mut wrong_length = good.clone();
        wrong_length[4] += 1;

        assert!(Movie::parse(&good).is_some());
        assert!(Movie::parse(&compressed).is_none());
        assert!(Movie::parse(&wrong_length).is_none());
        assert!(Movie::parse(b"GFX").is_none());
        assert!(Movie::parse(&[]).is_none());
    }

    #[test]
    fn replacing_a_shape_keeps_every_other_tag_and_fixes_the_length() {
        let sprite = tag(DEFINE_SPRITE, &[1, 0, 1, 0]);
        let kept = tag(DEFINE_SHAPE_3, &[8, 0, 0xAA]);
        let original = movie(&[
            sprite.clone(),
            tag(DEFINE_SHAPE_3, &[7, 0, 0xAA]),
            kept.clone(),
            tag(END, &[]),
        ]);
        let new = [7, 0, 1, 2, 3, 4, 5];

        let replaced = Movie::parse(&original)
            .unwrap()
            .replace_shapes(&[body(7, &new)])
            .unwrap();

        let expected = movie(&[sprite, long_tag(DEFINE_SHAPE_3, &new), kept, tag(END, &[])]);
        assert_eq!(replaced, expected);
    }

    #[test]
    fn a_body_that_names_no_shape_once_is_refused() {
        let twice = movie(&[
            tag(DEFINE_SHAPE_3, &[7, 0]),
            tag(DEFINE_SHAPE_3, &[7, 0]),
            tag(END, &[]),
        ]);
        let once = movie(&[tag(DEFINE_SHAPE_3, &[7, 0]), tag(END, &[])]);

        let twice = Movie::parse(&twice).unwrap();
        let once = Movie::parse(&once).unwrap();

        assert_eq!(twice.shape_counts(), &HashMap::from([(7, 2)]));
        assert_eq!(twice.replace_shapes(&[body(7, &[7, 0])]), None);
        assert_eq!(once.replace_shapes(&[body(8, &[8, 0])]), None);
        assert_eq!(
            once.replace_shapes(&[body(7, &[7, 0, 1]), body(7, &[7, 0, 2])]),
            None
        );
    }

    #[test]
    fn a_shape_gives_its_bounds_and_solid_colour() {
        let point = |x, y| Point { x, y };
        let outline = Contour {
            start: point(-40, 10),
            edges: [point(300, 10), point(300, 700), point(-40, 10)]
                .map(Edge::Line)
                .to_vec(),
        };
        let written = shape(7, [1, 2, 3, 4], &[outline]).unwrap();
        // A gradient fill (type 0x10) has no one colour; a long count is
        // read past.
        let gradient = [&[8, 0, 0x08, 0][..], &[0xFF, 1, 0, 0x10]].concat();
        let long = [&[9, 0, 0x08, 0][..], &[0xFF, 1, 0, 0, 9, 8, 7, 6]].concat();
        let movie = movie(&[
            long_tag(DEFINE_SHAPE_3, &written.bytes),
            tag(DEFINE_SHAPE_3, &gradient),
            tag(DEFINE_SHAPE_3, &long),
            tag(END, &[]),
        ]);

        let parsed = Movie::parse(&movie).unwrap();

        let look = parsed.shape_look(7).unwrap();
        assert_eq!((look.low, look.high), (point(-40, 10), point(300, 700)));
        assert_eq!(look.rgba, Some([1, 2, 3, 4]));
        assert_eq!(parsed.shape_look(8).unwrap().rgba, None);
        assert_eq!(parsed.shape_look(9).unwrap().rgba, Some([9, 8, 7, 6]));
        assert_eq!(parsed.shape_look(10), None);
    }

    #[test]
    fn a_shape_tag_too_short_for_an_id_names_no_shape() {
        // The empty shape's id would otherwise be read from the next tag's
        // header, which reads as 7.
        let movie = movie(&[tag(DEFINE_SHAPE_3, &[]), tag(END, &[0; 7])]);

        let parsed = Movie::parse(&movie).unwrap();

        assert!(parsed.shape_counts().is_empty());
        assert_eq!(parsed.replace_shapes(&[body(7, &[7, 0])]), None);
    }

    #[test]
    fn a_sprite_lists_what_each_placement_does_frame_by_frame() {
        let own = [
            // Places character 0x0102 at depth 1, with a matrix.
            tag(PLACE_OBJECT_2, &[0b110, 1, 0, 2, 1, 0]),
            // Replaces the character at depth 1 with 0x0003.
            tag(PLACE_OBJECT_2, &[0b011, 1, 0, 3, 0]),
            // Places character 9 at depth 2 as a mask.
            tag(PLACE_OBJECT_2, &[0x46, 2, 0, 9, 0]),
            tag(SHOW_FRAME, &[]),
            // Moves the character at depth 1.
            tag(PLACE_OBJECT_2, &[0b101, 1, 0, 0]),
            tag(REMOVE_OBJECT_2, &[1, 0]),
            tag(PLACE_OBJECT_3, &[0, 0, 4, 0]),
            tag(END, &[]),
        ]
        .concat();
        let sprite = [&[5, 0, 2, 0][..], &own].concat();
        let movie = movie(&[tag(DEFINE_SPRITE, &sprite), tag(END, &[])]);

        let sprites = Movie::parse(&movie).unwrap().sprites();

        let at = |frame, depth, change| Placement {
            frame,
            depth: Depth(depth),
            change,
        };
        assert_eq!(
            sprites,
            Some(vec![Sprite {
                id: 5,
                placements: vec![
                    at(0, 1, Change::Place(0x0102)),
                    at(0, 1, Change::Replace(3)),
                    at(0, 2, Change::Mask(9)),
                    at(1, 1, Change::Modify),
                    at(1, 1, Change::Remove),
                    at(1, 4, Change::Unread),
                ],
            }])
        );
    }

    #[test]
    fn a_placement_too_short_for_its_fields_is_refused() {
        // Names a character, but its body ends after the depth.
        let own = [tag(PLACE_OBJECT_2, &[0b10, 1, 0]), tag(END, &[])].concat();
        let sprite = [&[5, 0, 1, 0][..], &own].concat();
        let movie = movie(&[
            tag(DEFINE_SPRITE, &sprite),
            tag(PLACE_OBJECT_2, &[0b10, 1]),
            tag(END, &[]),
        ]);

        let parsed = Movie::parse(&movie).unwrap();

        assert_eq!(parsed.sprites(), None);
        assert_eq!(parsed.timeline(), None);
    }

    #[test]
    fn classes_are_read_name_by_name_and_a_cut_table_is_refused() {
        let table = [&[2, 0, 5, 0][..], b"first\0", &[6, 0], b"second\0"].concat();
        let good = movie(&[tag(SYMBOL_CLASS, &table), tag(END, &[])]);
        let cut = movie(&[tag(SYMBOL_CLASS, &table[..table.len() - 1]), tag(END, &[])]);

        assert_eq!(
            Movie::parse(&good).unwrap().classes(),
            Some(vec![(5, &b"first"[..]), (6, &b"second"[..])])
        );
        assert_eq!(Movie::parse(&cut).unwrap().classes(), None);
    }

    #[test]
    fn a_copied_sprite_is_exported_with_fresh_shapes_and_a_class_script() {
        let place = |depth: u8, character: u8| tag(PLACE_OBJECT_2, &[0b110, depth, 0, character, 0, 0]);
        let own = [place(1, 1), place(2, 2), tag(SHOW_FRAME, &[]), tag(END, &[])].concat();
        let sprite = [&[3, 0, 1, 0][..], &own].concat();
        let table = [&[1, 0, 3, 0][..], b"a.b.Main_Button_5\0"].concat();
        let original = movie(&[
            long_tag(DEFINE_SHAPE_3, &[1, 0, 0xAA]),
            long_tag(DEFINE_SHAPE_3, &[2, 0, 0xBB]),
            tag(DEFINE_SPRITE, &sprite),
            tag(super::DO_ABC, &[1, 0, 0, 0, b'x', 0]),
            tag(SYMBOL_CLASS, &table),
            tag(END, &[]),
        ]);
        let parsed = Movie::parse(&original).unwrap();
        let copies = [super::SpriteCopy { sprite: 3, class: "a.b.Main_Button_205".to_owned() }];

        let copied = parsed.with_copies(&copies).unwrap();

        let movie = Movie::parse(&copied).unwrap();
        let classes = movie.classes().unwrap();
        assert_eq!(classes.len(), 2);
        assert_eq!(classes[0], (3, &b"a.b.Main_Button_5"[..]));
        let (copy, name) = classes[1];
        assert_eq!(name, b"a.b.Main_Button_205");
        let sprites = movie.sprites().unwrap();
        let placed: Vec<u16> = sprites
            .iter()
            .find(|s| s.id == copy)
            .unwrap()
            .placements
            .iter()
            .map(|p| match p.change {
                Change::Place(id) => id,
                other => panic!("{other:?}"),
            })
            .collect();
        assert_eq!(placed.len(), 2);
        assert!(placed.iter().all(|id| ![1, 2, 3].contains(id)), "fresh shapes");
        for (id, look) in placed.iter().zip([0xAA, 0xBB]) {
            assert_eq!(movie.shape_counts().get(id), Some(&1));
            let body = movie.bodies(DEFINE_SHAPE_3).find(|b| super::u16_at(b, 0) == Some(*id)).unwrap();
            assert_eq!(body[2], look, "the copy draws what the original draws");
        }
        assert_eq!(movie.shape_counts().get(&1), Some(&1), "the original keeps its shapes");
        let scripts: Vec<&[u8]> = movie.bodies(super::DO_ABC).collect();
        assert_eq!(scripts.len(), 2);
        assert!(scripts[1].starts_with(b"\x01\0\0\0nocx_icons\0\x10\0\x2e\0"));
        assert!(scripts[1].windows(15).any(|w| w == b"Main_Button_205"), "the script names the class");
        assert_eq!(movie.with_copies(&[]).unwrap(), copied);
    }

    #[test]
    fn a_movie_without_a_script_gets_no_copies() {
        let own = [tag(PLACE_OBJECT_2, &[0b110, 1, 0, 1, 0, 0]), tag(END, &[])].concat();
        let sprite = [&[3, 0, 1, 0][..], &own].concat();
        let table = [&[1, 0, 3, 0][..], b"a.Main_Button_5\0"].concat();
        let original =
            movie(&[long_tag(DEFINE_SHAPE_3, &[1, 0]), tag(DEFINE_SPRITE, &sprite), tag(SYMBOL_CLASS, &table), tag(END, &[])]);
        let copies = [super::SpriteCopy { sprite: 3, class: "a.Main_Button_205".to_owned() }];

        assert_eq!(Movie::parse(&original).unwrap().with_copies(&copies), None);
    }

    #[test]
    fn a_clockwise_triangle_is_filled_with_style_zero() {
        let triangle = lines(point(0, 0), &[point(20, 0), point(0, 20), point(0, 0)]);

        let body = shape(7, [0xFF; 4], &[triangle]).unwrap();

        assert_eq!(body.id, 7);
        assert_eq!(
            body.bytes,
            [
                0x07, 0x00, // the id
                0x30, 0x0A, 0x00, 0xA0, // bounds 0..20 by 0..20 in 6-bit fields
                0x01, 0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0x00,
                0x10, // one solid fill, one fill bit
                0x0C, 0x27, 0x4A, 0x80, 0x69, 0xB1, 0x4D, 0x20, 0x58,
                0x00, // move, three lines, end
            ]
        );
    }

    #[test]
    fn a_curve_is_written_as_a_control_and_an_anchor_delta() {
        let leaf = Contour {
            start: point(10, 10),
            edges: vec![
                Edge::Curve {
                    control: point(30, 10),
                    to: point(30, 30),
                },
                Edge::Line(point(10, 10)),
            ],
        };

        let body = shape(1, [0, 0, 0, 0xFF], &[leaf]).unwrap();

        assert_eq!(
            body.bytes,
            [
                0x01, 0x00, // the id
                0x31, 0x4F, 0x14, 0xF0, // bounds 10..30 by 10..30 in 6-bit fields
                0x01, 0x00, 0x00, 0x00, 0x00, 0xFF, 0x00,
                0x10, // one solid fill, one fill bit
                0x0C, 0xAA, 0x56, 0x45, 0x00, 0x01, 0x4D, 0x36, 0x58,
                0x00, // move, a curve, a line, end
            ]
        );
    }

    #[test]
    fn only_the_first_contour_sets_the_fill_and_every_contour_moves() {
        let triangle = lines(point(0, 0), &[point(0, 20), point(20, 0), point(0, 0)]);
        let outer = lines(
            point(0, 0),
            &[point(0, 40), point(40, 40), point(40, 0), point(0, 0)],
        );
        let hole = lines(
            point(10, 10),
            &[point(30, 10), point(30, 30), point(10, 30), point(10, 10)],
        );

        let triangle = shape(1, [0; 4], &[triangle]).unwrap();
        let ring = shape(2, [0; 4], &[hole, outer]).unwrap();

        // Bounds of 6-bit fields take 4 bytes, of 7-bit fields 5.
        assert_eq!(record_flags(&triangle, 4), [0b00011]);
        assert_eq!(record_flags(&ring, 5), [0b00011, 0b00001]);
    }

    #[test]
    fn an_outlined_shape_carries_its_stroke_and_grows_its_bounds() {
        // A square from 50 to 1230, stroked 30 twips wide: the stroke is
        // centred on the edge and so reaches 15 twips further on each side.
        let cap = lines(
            point(50, 50),
            &[
                point(1230, 50),
                point(1230, 1230),
                point(50, 1230),
                point(50, 50),
            ],
        );
        let stroke = Outline {
            width: 30,
            rgba: [0, 0, 0, 0xFF],
        };

        let body =
            outlined(9, [0xED, 0xEE, 0xF0, 0xFF], std::slice::from_ref(&cap), Some(stroke)).unwrap();

        // Read the record apart from the writer, bit by bit: the bounds, the
        // fill styles, the line styles, then the index field widths.
        struct Bits<'a> {
            bytes: &'a [u8],
            at: usize,
        }
        impl Bits<'_> {
            fn take(&mut self, count: u32) -> u32 {
                let mut value = 0u32;
                for _ in 0..count {
                    value = (value << 1)
                        | u32::from((self.bytes[self.at / 8] >> (7 - self.at % 8)) & 1);
                    self.at += 1;
                }
                value
            }
            fn signed(&mut self, count: u32) -> i32 {
                if count == 0 {
                    return 0;
                }
                let value = self.take(count);
                let unused = 32 - count;
                ((value << unused).cast_signed()) >> unused
            }
        }
        let mut bits = Bits {
            bytes: &body.bytes,
            at: 16, // after the two-byte id
        };
        let width = bits.take(5);
        let (x_min, x_max, y_min, y_max) = (
            bits.signed(width),
            bits.signed(width),
            bits.signed(width),
            bits.signed(width),
        );
        // The stroke reaches half its width past the contour on every side.
        assert_eq!([x_min, x_max, y_min, y_max], [35, 1245, 35, 1245]);

        // Byte-aligned: the fill styles.
        bits.at = bits.at.div_ceil(8) * 8;
        assert_eq!(bits.take(8), 1, "one fill style");
        assert_eq!(bits.take(8), 0, "a solid fill");
        let mut fill = [0u8; 4];
        for byte in &mut fill {
            *byte = bits.take(8) as u8;
        }
        assert_eq!(fill, [0xED, 0xEE, 0xF0, 0xFF]);

        // Then the line styles: one, a width in twips and its RGBA. The
        // styles are byte-aligned, so the width is two bytes, little-endian.
        assert_eq!(bits.take(8), 1, "one line style");
        let (low, high) = (bits.take(8), bits.take(8));
        assert_eq!(u16::from(low as u8) | u16::from(high as u8) << 8, 30);
        let mut line = [0u8; 4];
        for byte in &mut line {
            *byte = bits.take(8) as u8;
        }
        assert_eq!(line, [0, 0, 0, 0xFF]);

        // Then the index field widths: one fill index and one line index.
        assert_eq!(bits.take(4), 1, "one fill-index bit");
        assert_eq!(bits.take(4), 1, "one line-index bit");
    }

    #[test]
    fn a_shape_without_an_outline_is_what_it_was() {
        // The no-outline path must stay byte-identical to `shape`, so that
        // every icon drawn without a stroke is unchanged.
        let cap = lines(
            point(0, 0),
            &[point(0, 20), point(20, 0), point(0, 0)],
        );

        let plain = shape(1, [0; 4], std::slice::from_ref(&cap)).unwrap();
        let same = outlined(1, [0; 4], &[cap], None).unwrap();

        assert_eq!(plain, same);
    }

    #[test]
    fn an_outline_of_no_width_is_refused() {
        let cap = lines(point(0, 0), &[point(0, 20), point(20, 0), point(0, 0)]);
        let nothing = Outline {
            width: 0,
            rgba: [0; 4],
        };

        assert!(outlined(1, [0; 4], &[cap], Some(nothing)).is_none());
    }

    #[test]
    fn an_outlined_shape_reads_back_with_its_fill() {
        // The movie's own reader must still find the fill and the bounds of
        // an outlined shape, as it culls and draws by them.
        let cap = lines(
            point(50, 50),
            &[
                point(1230, 50),
                point(1230, 1230),
                point(50, 1230),
                point(50, 50),
            ],
        );
        let stroke = Outline {
            width: 30,
            rgba: [0, 0, 0, 0xFF],
        };
        let body = outlined(5, [0xED, 0xEE, 0xF0, 0xFF], &[cap], Some(stroke)).unwrap();

        let movie = movie(&[long_tag(DEFINE_SHAPE_3, &body.bytes), tag(END, &[])]);
        let parsed = Movie::parse(&movie).unwrap();

        let look = parsed.shape_look(5).expect("the outlined shape is read");
        assert_eq!(look.rgba, Some([0xED, 0xEE, 0xF0, 0xFF]));
        assert_eq!([look.low.x, look.high.x, look.low.y, look.high.y], [35, 1245, 35, 1245]);
    }

    #[test]
    fn a_movie_with_a_button_says_so() {
        let plain = movie(&[tag(END, &[])]);
        let with_button = movie(&[tag(34, &[1, 0, 0, 0, 0, 0]), tag(END, &[])]);

        assert!(!Movie::parse(&plain).unwrap().defines_buttons());
        assert!(Movie::parse(&with_button).unwrap().defines_buttons());
    }

    #[test]
    fn an_outline_moves_into_other_points() {
        let contour = lines(point(1, 2), &[point(3, 4), point(1, 2)]);

        let moved = contour.map(|p| [f64::from(p.x) / 2.0, f64::from(p.y)]);

        assert_eq!(moved.start, [0.5, 2.0]);
        assert_eq!(
            moved.edges,
            [Edge::Line([1.5, 4.0]), Edge::Line([0.5, 2.0])]
        );
        assert_eq!(
            moved.points().collect::<Vec<_>>(),
            [[0.5, 2.0], [1.5, 4.0], [1.5, 4.0], [0.5, 2.0], [0.5, 2.0]]
        );
    }

    #[test]
    fn a_shape_without_contours_is_empty() {
        let body = shape(0x0102, [0, 0, 0, 0xFF], &[]).unwrap();

        assert_eq!(
            body.bytes,
            [
                0x02, 0x01, 0x08, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0xFF, 0x00, 0x10, 0x00
            ]
        );
    }

    #[test]
    fn an_edge_too_long_for_its_record_is_refused() {
        let long = lines(point(0, 0), &[point(1 << 16, 0), point(0, 0)]);
        let far = lines(
            point(i32::MAX, 0),
            &[point(i32::MIN, 0), point(i32::MAX, 0)],
        );

        assert_eq!(shape(1, [0; 4], &[long]), None);
        assert_eq!(shape(1, [0; 4], &[far]), None);
    }

    #[test]
    fn a_contour_that_does_not_end_where_it_starts_is_refused() {
        let open = lines(point(0, 0), &[point(20, 0), point(0, 20)]);
        let empty = lines(point(0, 0), &[]);

        assert_eq!(shape(1, [0; 4], &[open]), None);
        assert_eq!(shape(1, [0; 4], &[empty]), None);
    }

    #[test]
    fn a_header_names_a_movie_of_its_own_length() {
        let header = *b"GFX\x0b\x20\0\0\0";

        assert!(names_movie(&header, 32));
        assert!(!names_movie(&header, 31));
        assert!(!names_movie(b"CFX\x0b\x20\0\0\0", 32));
    }
}
