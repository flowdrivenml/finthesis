//! Unpack, open archives and name the row format of every data file inside.
//! Types come from content, never from file names. Nothing is extracted under a
//! member's own name, so an archive cannot write outside the scratch directory.
use super::error::{CleanError, Result};
use std::{
    cell::Cell,
    fs::File,
    io::{self, BufReader, Read, Seek, SeekFrom},
    path::{Path, PathBuf},
    rc::Rc,
};

#[derive(Debug, Clone, Copy)]
pub struct Limits {
    pub unpacked_bytes: u64,
    pub members: u64,
    pub layers: u32,
    pub record_bytes: usize,
}
impl Default for Limits {
    fn default() -> Self {
        Self {
            unpacked_bytes: 200 << 30,
            members: 10_000,
            layers: 8,
            record_bytes: 16 << 20,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Format {
    Csv,
    Json,
    Parquet,
    ArrowFile,
    ArrowStream,
    Xlsx,
    Dbn,
}
impl Format {
    pub fn label(self) -> &'static str {
        match self {
            Self::Csv => "CSV",
            Self::Json => "JSON",
            Self::Parquet => "PARQUET",
            Self::ArrowFile | Self::ArrowStream => "ARROW",
            Self::Xlsx => "XLSX",
            Self::Dbn => "DBN",
        }
    }
}

pub enum Data<'a> {
    Stream(&'a mut dyn Read),
    File(&'a Path),
}

pub struct Leaf<'a> {
    pub member: Option<String>,
    pub layers: Vec<&'static str>,
    pub format: Format,
    pub data: Data<'a>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flow {
    Continue,
    Stop,
}

pub type Visitor<'v> = dyn FnMut(Leaf<'_>) -> Result<Flow> + 'v;

struct Counting<R> {
    inner: R,
    used: Rc<Cell<u64>>,
    limit: u64,
}
impl<R: Read> Read for Counting<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let count = self.inner.read(out)?;
        let used = self.used.get().saturating_add(count as u64);
        if used > self.limit {
            return Err(io::Error::other(format!(
                "unpacked size limit of {} bytes exceeded",
                self.limit
            )));
        }
        self.used.set(used);
        Ok(count)
    }
}

/// An LZ4 frame that stops between blocks decodes "successfully", so the frame
/// structure is followed here and an input without its end mark is rejected.
struct Lz4Frames<R> {
    inner: R,
    state: Lz4State,
    buffer: Vec<u8>,
}
#[derive(Clone, Copy)]
enum Lz4State {
    Magic,
    Flags,
    Skip { left: u64, next: Lz4Next },
    Block { flags: u8 },
}
#[derive(Clone, Copy)]
enum Lz4Next {
    Magic,
    Block { flags: u8 },
}
impl<R: Read> Lz4Frames<R> {
    fn follow(&mut self, mut bytes: &[u8]) {
        while !bytes.is_empty() {
            match self.state {
                Lz4State::Skip { left, next } => {
                    let take = left.min(bytes.len() as u64);
                    bytes = &bytes[take as usize..];
                    let left = left - take;
                    self.state = match (left, next) {
                        (0, Lz4Next::Magic) => Lz4State::Magic,
                        (0, Lz4Next::Block { flags }) => Lz4State::Block { flags },
                        _ => Lz4State::Skip { left, next },
                    };
                }
                Lz4State::Magic | Lz4State::Block { .. } => {
                    self.buffer.push(bytes[0]);
                    bytes = &bytes[1..];
                    if self.buffer.len() < 4 {
                        continue;
                    }
                    let word = u32::from_le_bytes(self.buffer[..4].try_into().expect("4 bytes"));
                    self.buffer.clear();
                    self.state = match self.state {
                        Lz4State::Magic => Lz4State::Flags,
                        Lz4State::Block { flags } if word == 0 => {
                            let checksum = if flags & 0x04 != 0 { 4 } else { 0 };
                            if checksum == 0 {
                                Lz4State::Magic
                            } else {
                                Lz4State::Skip {
                                    left: checksum,
                                    next: Lz4Next::Magic,
                                }
                            }
                        }
                        Lz4State::Block { flags } => Lz4State::Skip {
                            left: u64::from(word & 0x7fff_ffff)
                                + if flags & 0x10 != 0 { 4 } else { 0 },
                            next: Lz4Next::Block { flags },
                        },
                        other => other,
                    };
                }
                Lz4State::Flags => {
                    let flags = bytes[0];
                    bytes = &bytes[1..];
                    let size = if flags & 0x08 != 0 { 8 } else { 0 };
                    let dictionary = if flags & 0x01 != 0 { 4 } else { 0 };
                    // Block descriptor, optional fields and header checksum.
                    self.state = Lz4State::Skip {
                        left: 2 + size + dictionary,
                        next: Lz4Next::Block { flags },
                    };
                }
            }
        }
    }
}
impl<R: Read> Read for Lz4Frames<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let count = self.inner.read(out)?;
        if count == 0 && !out.is_empty() {
            if !(matches!(self.state, Lz4State::Magic) && self.buffer.is_empty()) {
                // Not UnexpectedEof: the decoder treats that as a clean end.
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "incomplete LZ4 frame",
                ));
            }
            return Ok(0);
        }
        self.follow(&out[..count]);
        Ok(count)
    }
}

/// Remembers the tail of a TAR stream, whose end mark is 1024 zero bytes.
struct Tail<R> {
    inner: R,
    length: u64,
    zeros: u64,
}
impl<R: Read> Read for Tail<R> {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let count = self.inner.read(out)?;
        self.length += count as u64;
        match out[..count].iter().rposition(|b| *b != 0) {
            Some(last) => self.zeros = (count - last - 1) as u64,
            None => self.zeros += count as u64,
        }
        Ok(count)
    }
}

struct Walk<'v, 'f> {
    limits: Limits,
    scratch: PathBuf,
    used: Rc<Cell<u64>>,
    members: u64,
    spills: u64,
    visit: &'v mut Visitor<'f>,
}

/// Call `visit` once for every data file found in `path`.
pub fn walk(path: &Path, limits: Limits, scratch: &Path, visit: &mut Visitor<'_>) -> Result<()> {
    let metadata = std::fs::metadata(path).map_err(CleanError::io)?;
    if !metadata.is_file() {
        return Err(CleanError::new("input", "Choose a regular file."));
    }
    if metadata.len() == 0 {
        return Err(CleanError::new("empty", "The file is empty."));
    }
    let mut walk = Walk {
        limits,
        scratch: scratch.into(),
        used: Rc::new(Cell::new(0)),
        members: 0,
        spills: 0,
        visit,
    };
    let mut file = BufReader::new(File::open(path).map_err(CleanError::io)?);
    walk.open(&mut file, Some(path), None, Vec::new())?;
    Ok(())
}

fn fill(reader: &mut dyn Read, size: usize) -> Result<Vec<u8>> {
    let mut head = Vec::with_capacity(size);
    reader
        .take(size as u64)
        .read_to_end(&mut head)
        .map_err(CleanError::read)?;
    Ok(head)
}

/// Names that ship beside data in archives and are never data themselves.
fn ignored(name: &str) -> bool {
    let last = name.rsplit('/').next().unwrap_or(name);
    let upper = last.to_ascii_uppercase();
    last.starts_with('.')
        || name.starts_with("__MACOSX/")
        || upper.starts_with("README")
        || upper.starts_with("LICENSE")
        || upper.ends_with(".MD")
}

fn safe_name(name: &str) -> Result<()> {
    let trimmed = name.strip_suffix('/').unwrap_or(name);
    let trimmed = trimmed.strip_prefix("./").unwrap_or(trimmed);
    if trimmed.is_empty()
        || name.contains('\\')
        || name.contains('\0')
        || name.starts_with('/')
        || name.as_bytes().get(1) == Some(&b':')
        || trimmed
            .split('/')
            .any(|part| part.is_empty() || part == "..")
    {
        return Err(CleanError::new(
            "unsafe_archive",
            format!("The archive has an unsafe file path: {name:?}"),
        ));
    }
    Ok(())
}

impl Walk<'_, '_> {
    fn open(
        &mut self,
        reader: &mut dyn Read,
        file: Option<&Path>,
        member: Option<String>,
        mut layers: Vec<&'static str>,
    ) -> Result<Flow> {
        if layers.len() as u32 >= self.limits.layers {
            return Err(CleanError::new(
                "limit",
                format!("The file has more than {} layers.", self.limits.layers),
            ));
        }
        let head = fill(reader, 1024)?;
        if head.is_empty() {
            return Err(CleanError::new("empty", "The file is empty."));
        }
        let magic = |m: &[u8]| head.starts_with(m);
        let compressed = if magic(&[0x1f, 0x8b]) {
            Some("GZ")
        } else if magic(&[0x28, 0xb5, 0x2f, 0xfd]) {
            Some("ZST")
        } else if magic(b"BZh") && head.get(3).is_some_and(u8::is_ascii_digit) {
            Some("BZ2")
        } else if magic(&[0xfd, b'7', b'z', b'X', b'Z', 0]) {
            Some("XZ")
        } else if magic(&[0x04, 0x22, 0x4d, 0x18]) {
            Some("LZ4")
        } else {
            None
        };
        let chain = io::Cursor::new(head.clone()).chain(reader);
        if let Some(label) = compressed {
            layers.push(label);
            let chain = BufReader::new(chain);
            let mut decoded: Box<dyn Read + '_> = match label {
                "GZ" => Box::new(flate2::bufread::MultiGzDecoder::new(chain)),
                "ZST" => Box::new(
                    zstd::stream::read::Decoder::with_buffer(chain).map_err(CleanError::read)?,
                ),
                "BZ2" => Box::new(bzip2::bufread::MultiBzDecoder::new(chain)),
                "XZ" => Box::new(lzma_rust2::XzReader::new(chain, true)),
                _ => Box::new(lz4_flex::frame::FrameDecoder::new(Lz4Frames {
                    inner: chain,
                    state: Lz4State::Magic,
                    buffer: Vec::new(),
                })),
            };
            let mut counted = Counting {
                inner: &mut decoded,
                used: Rc::clone(&self.used),
                limit: self.limits.unpacked_bytes,
            };
            let flow = self.open(&mut counted, None, member, layers)?;
            if flow == Flow::Continue {
                drain(&mut counted)?;
            }
            return Ok(flow);
        }
        let mut chain = chain;
        if head.len() > 262 && &head[257..262] == b"ustar" {
            layers.push("TAR");
            return self.tar(&mut chain, member, layers);
        }
        if magic(b"PK\x03\x04") || magic(b"PK\x05\x06") {
            let spilled;
            let path = match file {
                Some(path) => path,
                None => {
                    spilled = self.spill(&mut chain)?;
                    spilled.path()
                }
            };
            return self.zip(path, member, layers);
        }
        let seekable = if magic(b"PAR1") {
            Some(Format::Parquet)
        } else if magic(b"ARROW1") {
            Some(Format::ArrowFile)
        } else {
            None
        };
        if let Some(format) = seekable {
            layers.push(format.label());
            let spilled;
            let path = match file {
                Some(path) => path,
                None => {
                    spilled = self.spill(&mut chain)?;
                    spilled.path()
                }
            };
            return (self.visit)(Leaf {
                member,
                layers,
                format,
                data: Data::File(path),
            });
        }
        let format = if magic(&[0xff, 0xff, 0xff, 0xff]) {
            Format::ArrowStream
        } else if magic(b"DBN") {
            Format::Dbn
        } else {
            let text = head.strip_prefix(&[0xef, 0xbb, 0xbf]).unwrap_or(&head);
            if text.contains(&0) {
                return Err(CleanError::new(
                    "unknown_type",
                    "This file type is not supported.",
                ));
            }
            match text.iter().find(|b| !b.is_ascii_whitespace()) {
                Some(b'{') => Format::Json,
                Some(b'[') => Format::Json,
                Some(_) => Format::Csv,
                None => return Err(CleanError::new("empty", "The file has no data.")),
            }
        };
        layers.push(format.label());
        (self.visit)(Leaf {
            member,
            layers,
            format,
            data: Data::Stream(&mut chain),
        })
    }

    fn count_member(&mut self) -> Result<()> {
        self.members += 1;
        if self.members > self.limits.members {
            return Err(CleanError::new(
                "limit",
                format!("The archive has more than {} files.", self.limits.members),
            ));
        }
        Ok(())
    }

    fn nested(member: &Option<String>, name: &str) -> String {
        match member {
            Some(outer) => format!("{outer}!{name}"),
            None => name.to_owned(),
        }
    }

    fn tar(
        &mut self,
        reader: &mut dyn Read,
        member: Option<String>,
        layers: Vec<&'static str>,
    ) -> Result<Flow> {
        let mut tail = Tail {
            inner: reader,
            length: 0,
            zeros: 0,
        };
        {
            let mut archive = tar::Archive::new(&mut tail);
            for entry in archive.entries().map_err(CleanError::read)? {
                let mut entry = entry.map_err(CleanError::read)?;
                self.count_member()?;
                let name = String::from_utf8_lossy(&entry.path_bytes()).into_owned();
                let kind = entry.header().entry_type();
                if kind.is_dir() {
                    safe_name(&name).or_else(|e| if name == "./" { Ok(()) } else { Err(e) })?;
                    continue;
                }
                safe_name(&name)?;
                if !kind.is_file() {
                    return Err(CleanError::new(
                        "unsafe_archive",
                        format!("The archive has a link or special file: {name}"),
                    ));
                }
                let size = entry.header().size().map_err(CleanError::read)?;
                let mut counted = Tail {
                    inner: &mut entry,
                    length: 0,
                    zeros: 0,
                };
                let flow = if ignored(&name) || size == 0 {
                    Flow::Continue
                } else {
                    let path = Self::nested(&member, name.trim_start_matches("./"));
                    self.open(&mut counted, None, Some(path), layers.clone())?
                };
                if flow == Flow::Stop {
                    return Ok(Flow::Stop);
                }
                drain(&mut counted)?;
                if counted.length < entry.size() {
                    return Err(CleanError::new(
                        "damaged",
                        format!("The archive is cut off inside {name}."),
                    ));
                }
            }
        }
        drain(&mut tail)?;
        if tail.length % 512 != 0 || tail.zeros < 1024 {
            return Err(CleanError::new(
                "damaged",
                "The TAR archive is cut off: its end mark is missing.",
            ));
        }
        Ok(Flow::Continue)
    }

    fn zip(
        &mut self,
        path: &Path,
        member: Option<String>,
        mut layers: Vec<&'static str>,
    ) -> Result<Flow> {
        let file = BufReader::new(File::open(path).map_err(CleanError::io)?);
        let mut archive = zip::ZipArchive::new(file).map_err(CleanError::read)?;
        if archive.index_for_name("xl/workbook.xml").is_some() {
            layers.push("XLSX");
            return (self.visit)(Leaf {
                member,
                layers,
                format: Format::Xlsx,
                data: Data::File(path),
            });
        }
        layers.push("ZIP");
        for index in 0..archive.len() {
            let mut entry = archive.by_index(index).map_err(CleanError::read)?;
            self.count_member()?;
            let name = entry.name().map_err(CleanError::read)?.into_owned();
            safe_name(&name)?;
            if entry
                .unix_mode()
                .is_some_and(|mode| !matches!(mode & 0o170000, 0 | 0o100000 | 0o040000))
            {
                return Err(CleanError::new(
                    "unsafe_archive",
                    format!("The archive has a link or special file: {name}"),
                ));
            }
            if entry.is_dir() || ignored(&name) || entry.size() == 0 {
                continue;
            }
            let nested = Self::nested(&member, &name);
            let mut counted = Counting {
                inner: &mut entry,
                used: Rc::clone(&self.used),
                limit: self.limits.unpacked_bytes,
            };
            if self.open(&mut counted, None, Some(nested), layers.clone())? == Flow::Stop {
                return Ok(Flow::Stop);
            }
            // Reading to the end also verifies the member checksum.
            drain(&mut counted)?;
        }
        Ok(Flow::Continue)
    }

    /// Formats that need seeking are copied to scratch space when nested.
    fn spill(&mut self, reader: &mut dyn Read) -> Result<Spilled> {
        self.spills += 1;
        let path = self.scratch.join(format!("spill-{}", self.spills));
        let spilled = Spilled(path);
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&spilled.0)
            .map_err(CleanError::io)?;
        let limit = self.limits.unpacked_bytes;
        let written = io::copy(&mut reader.take(limit + 1), &mut file).map_err(CleanError::read)?;
        if written > limit {
            return Err(CleanError::new(
                "limit",
                format!("unpacked size limit of {limit} bytes exceeded"),
            ));
        }
        file.seek(SeekFrom::Start(0)).map_err(CleanError::io)?;
        Ok(spilled)
    }
}

struct Spilled(PathBuf);
impl Spilled {
    fn path(&self) -> &Path {
        &self.0
    }
}
impl Drop for Spilled {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

pub fn drain(reader: &mut dyn Read) -> Result<()> {
    io::copy(reader, &mut io::sink()).map_err(CleanError::read)?;
    Ok(())
}
