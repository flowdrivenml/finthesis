//! Single-slot display channel for a supervised Engine job. Only the monitor
//! thread paints frames. The compute path never waits for a connected terminal.
use crossterm::event::KeyCode;
use ratatui::{Frame, Terminal, backend::TestBackend, buffer::Cell};
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    fs::{self, File},
    io::{self, Read},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::{Path, PathBuf},
};

const LIMIT: usize = 4 * 1024 * 1024;
const MAX_WIDTH: u16 = 240;
const MAX_HEIGHT: u16 = 80;

pub(super) fn private(dir: &Path) -> bool {
    dir.is_absolute()
        && dir.symlink_metadata().is_ok_and(|info| {
            // SAFETY: geteuid has no preconditions or failure cases.
            info.is_dir() && info.mode() & 0o077 == 0 && info.uid() == unsafe { libc::geteuid() }
        })
}

fn directory() -> Option<PathBuf> {
    std::env::var_os("FINTHESIS_MONITOR_DIR")
        .map(PathBuf::from)
        .filter(|dir| private(dir))
}

pub fn enabled() -> bool {
    directory().is_some()
}

pub(super) fn read(path: &Path, limit: usize) -> io::Result<Vec<u8>> {
    let file = File::options()
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW)
        .open(path)?;
    if !file.metadata()?.is_file() {
        return Err(io::ErrorKind::InvalidData.into());
    }
    let mut bytes = Vec::new();
    file.take(limit as u64 + 1).read_to_end(&mut bytes)?;
    if bytes.len() > limit {
        return Err(io::ErrorKind::InvalidData.into());
    }
    Ok(bytes)
}

pub(super) fn replace(dir: &Path, name: &str, bytes: &[u8]) -> io::Result<()> {
    use std::io::Write;
    let pending = dir.join(format!(".{name}.{}", std::process::id()));
    let mut output = File::options()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(&pending)?;
    output
        .write_all(bytes)
        .and_then(|()| fs::rename(&pending, dir.join(name)))
        .inspect_err(|_| {
            let _ = fs::remove_file(pending);
        })
}

fn dimensions(size: &[u8]) -> (u16, u16) {
    let mut words = std::str::from_utf8(size)
        .unwrap_or_default()
        .split_whitespace();
    let mut next = || words.next().and_then(|s| s.parse::<u16>().ok());
    (
        next().unwrap_or(130).clamp(80, MAX_WIDTH),
        next().unwrap_or(38).clamp(22, MAX_HEIGHT),
    )
}

pub(super) fn printable(c: char) -> bool {
    !c.is_control() && !matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}')
}

// Only display navigation can cross this channel. Never accept arbitrary
// terminal input or a cancellation request here. A new stage has its own PID.
const NAVIGATION: &[KeyCode] = &[
    KeyCode::Up,
    KeyCode::Down,
    KeyCode::PageUp,
    KeyCode::PageDown,
    KeyCode::Home,
    KeyCode::End,
    KeyCode::Tab,
    KeyCode::Enter,
    KeyCode::Char('d'),
    KeyCode::Char('D'),
    KeyCode::Char('?'),
    KeyCode::Char('a'),
    KeyCode::Backspace,
];

#[derive(Default, Serialize, Deserialize)]
pub(super) struct Navigation {
    engine: u32,
    viewer: u32,
    sequence: u64,
    recent: Vec<u8>,
}

impl Navigation {
    pub fn send(&mut self, dir: &Path, engine: u32, key: KeyCode) {
        let Some(code) = NAVIGATION.iter().position(|k| *k == key) else {
            return;
        };
        if self.engine != engine {
            *self = Self {
                engine,
                viewer: std::process::id(),
                ..Self::default()
            };
        }
        if self.recent.len() == 32 {
            self.recent.remove(0);
        }
        self.recent.push(code as u8);
        self.sequence += 1;
        if let Ok(bytes) = serde_json::to_vec(self) {
            let _ = replace(dir, "navigation", &bytes);
        }
    }

    fn receive(&self, last: &mut (u32, u64)) -> Vec<KeyCode> {
        if self.engine != std::process::id() || self.recent.len() > 32 {
            return Vec::new();
        }
        let count = if last.0 == self.viewer {
            self.sequence.saturating_sub(last.1)
        } else {
            self.sequence
        };
        *last = (self.viewer, self.sequence);
        self.recent[self.recent.len().saturating_sub(count as usize)..]
            .iter()
            .filter_map(|&code| NAVIGATION.get(usize::from(code)).copied())
            .map(|code| {
                if code == KeyCode::Backspace {
                    KeyCode::Esc
                } else {
                    code
                }
            })
            .collect()
    }
}

pub(super) fn keys() -> Vec<KeyCode> {
    thread_local! { static LAST: std::cell::RefCell<(u32,u64)> = const { std::cell::RefCell::new((0,0)) }; }
    directory()
        .and_then(|d| read(&d.join("navigation"), 512).ok())
        .and_then(|bytes| serde_json::from_slice::<Navigation>(&bytes).ok())
        .map(|nav| LAST.with_borrow_mut(|last| nav.receive(last)))
        .unwrap_or_default()
}

/// A per-frame cell dictionary keeps the channel bounded even on wide displays.
#[derive(Serialize, Deserialize)]
pub(super) struct Snapshot {
    version: u8,
    pub engine: u32,
    pub width: u16,
    pub height: u16,
    palette: Vec<Cell>,
    indices: Vec<u16>,
}

impl Snapshot {
    fn capture(size: (u16, u16), draw: impl FnOnce(&mut Frame<'_>)) -> Self {
        let (width, height) = size;
        let mut terminal = Terminal::new(TestBackend::new(width, height)).unwrap();
        let completed = terminal.draw(draw).unwrap();
        let mut lookup = HashMap::new();
        let mut palette = Vec::new();
        let indices = completed
            .buffer
            .content
            .iter()
            .map(|cell| {
                *lookup.entry(cell).or_insert_with(|| {
                    let index = palette.len() as u16;
                    palette.push(cell.clone());
                    index
                })
            })
            .collect();
        Self {
            version: 1,
            engine: std::process::id(),
            width,
            height,
            palette,
            indices,
        }
    }

    pub fn load(dir: &Path) -> Option<Self> {
        let bytes = read(&dir.join("frame.json"), LIMIT).ok()?;
        let frame: Self = serde_json::from_slice(&bytes).ok()?;
        (frame.version == 1
            && (1..=MAX_WIDTH).contains(&frame.width)
            && (1..=MAX_HEIGHT).contains(&frame.height)
            && frame.indices.len() == usize::from(frame.width * frame.height)
            && frame
                .indices
                .iter()
                .all(|i| usize::from(*i) < frame.palette.len())
            && frame
                .palette
                .iter()
                .all(|cell| cell.symbol().len() <= 64 && cell.symbol().chars().all(printable)))
        .then_some(frame)
    }

    pub fn cell(&self, x: u16, y: u16) -> &Cell {
        &self.palette[usize::from(self.indices[usize::from(y * self.width + x)])]
    }
}

/// A viewer or channel failure must never affect the computation or its receipts.
pub fn publish(draw: impl FnOnce(&mut Frame<'_>)) {
    let Some(dir) = directory() else { return };
    let size = dimensions(&read(&dir.join("size"), 32).unwrap_or_default());
    let frame = Snapshot::capture(size, draw);
    if let Ok(bytes) = serde_json::to_vec(&frame)
        && bytes.len() <= LIMIT
    {
        let _ = replace(&dir, "frame.json", &bytes);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ratatui::{style::Stylize, widgets::Paragraph};

    #[test]
    fn bounded_display_keys_are_delivered_once_and_never_cancel() {
        let folder = tempfile::tempdir().unwrap();
        let mut nav = Navigation::default();
        for _ in 0..50 {
            nav.send(folder.path(), std::process::id(), KeyCode::Down)
        }
        nav.send(folder.path(), std::process::id(), KeyCode::Char('c'));
        let mut last = (0, 0);
        assert_eq!(nav.receive(&mut last), vec![KeyCode::Down; 32]);
        assert!(nav.receive(&mut last).is_empty());
        nav.send(folder.path(), std::process::id(), KeyCode::Backspace);
        assert_eq!(nav.receive(&mut last), vec![KeyCode::Esc]);
        nav.engine += 1;
        assert!(nav.receive(&mut (0, 0)).is_empty());
    }
    #[test]
    fn bounded_display_round_trip() {
        assert_eq!(dimensions(b"10 1200"), (80, 80));
        let folder = tempfile::tempdir().unwrap();
        let snapshot = Snapshot::capture((120, 30), |f| {
            f.render_widget(Paragraph::new("Σ").cyan(), f.area())
        });
        let write = |s: &Snapshot| {
            replace(folder.path(), "frame.json", &serde_json::to_vec(s).unwrap()).unwrap()
        };
        write(&snapshot);
        let mut restored = Snapshot::load(folder.path()).unwrap();
        assert_eq!(restored.cell(0, 0).symbol(), "Σ");
        assert_eq!(restored.cell(0, 0).fg, ratatui::style::Color::Cyan);
        restored.palette[0].set_symbol("\x1b[0m");
        write(&restored);
        assert!(Snapshot::load(folder.path()).is_none());
        restored.palette[0].set_symbol("a");
        restored.indices[0] = u16::MAX;
        write(&restored);
        assert!(Snapshot::load(folder.path()).is_none());
    }
}
