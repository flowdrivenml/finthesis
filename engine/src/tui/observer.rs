//! Terminal-only client. It never starts an Engine job or signals its process.
use super::frames::{self, Snapshot};
use crate::shared::terminal::{guard::TerminalGuard, interrupt::InterruptSignals, palette::*};
use crossterm::event::{self, Event, KeyCode, KeyEventKind, KeyModifiers};
use ratatui::{
    Frame, Terminal,
    backend::CrosstermBackend,
    layout::Rect,
    style::Stylize,
    text::Line,
    widgets::{Block, Paragraph, Wrap},
};
use serde::Deserialize;
use std::{
    fs::File,
    io::{self, IsTerminal, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
    time::Duration,
};

#[derive(Deserialize, PartialEq)]
struct Status {
    operation: String,
    stage: String,
    state: String,
    message: String,
    hold: bool,
    inline: bool,
    owner: i32,
}

impl Status {
    fn load(dir: &Path) -> io::Result<Self> {
        let bytes = frames::read(&dir.join("status.json"), 8192)?;
        let value: Self = serde_json::from_slice(&bytes)?;
        if value.owner <= 1
            || ![&value.operation, &value.state, &value.stage, &value.message]
                .iter()
                .all(|text| text.chars().all(frames::printable))
        {
            return Err(io::ErrorKind::InvalidData.into());
        }
        Ok(value)
    }

    fn alive(&self) -> bool {
        // SAFETY: signal zero checks existence only. Never send a signal to the owner.
        unsafe { libc::kill(self.owner, 0) == 0 }
    }
}

#[derive(Default)]
struct View {
    frame: Option<Snapshot>,
    offset: (u16, u16),
}

impl View {
    fn draw(&mut self, f: &mut Frame<'_>, status: &Status) {
        let area = f.area();
        if area.is_empty() {
            return;
        }
        let (w, h) = (area.width, area.height.saturating_sub(2));
        let color = match status.state.as_str() {
            "complete" => GREEN,
            "cancelled" | "failed" => RED,
            _ => CYAN,
        };
        f.render_widget(Block::default().bg(BG).fg(FG), area);
        let header = Line::from(vec![
            " FinThesis  ".fg(GOLD).bold(),
            format!("{}  ·  {}  ", status.operation, status.stage).fg(FG),
            status.state.to_uppercase().fg(color).bold(),
            format!("  {}", status.message).fg(FG),
        ]);
        f.render_widget(header, Rect::new(0, 0, w, 1));
        if h == 0 {
            return;
        }
        let mut pan = "";
        if let Some(frame) = &self.frame {
            let (x, y) = &mut self.offset;
            *x = (*x).min(frame.width.saturating_sub(w));
            *y = (*y).min(frame.height.saturating_sub(h));
            if w < frame.width || h < frame.height {
                pan = "   Shift+arrows pan"
            }
            let buffer = f.buffer_mut();
            for row in 0..h.min(frame.height - *y) {
                for col in 0..w.min(frame.width - *x) {
                    buffer[(col, row + 1)].clone_from(frame.cell(*x + col, *y + row));
                }
            }
        } else {
            let text = if status.state == "running" {
                "Waiting for Engine execution. Acquisition, preparation and reuse may precede the first Engine frame."
            } else if status.message.is_empty() {
                "No Engine frame was received. Inspect the retained run for details."
            } else {
                &status.message
            };
            f.render_widget(
                Paragraph::new(text).fg(MUTED).wrap(Wrap { trim: true }),
                Rect::new(1, 1 + h / 2, w.saturating_sub(2), h - h / 2),
            );
        }
        let keys = if status.state != "running" {
            "q / Esc close"
        } else if status.inline {
            "q / Esc detach   Ctrl+C cancel operation"
        } else {
            "q / Esc detach   Processing continues"
        };
        f.render_widget(
            Line::from(format!(" {keys}{pan}")).fg(MUTED),
            Rect::new(0, h + 1, w, 1),
        );
    }

    fn key(&mut self, key: KeyCode) -> bool {
        let (x, y) = &mut self.offset;
        match key {
            KeyCode::Esc | KeyCode::Char('q' | 'Q') => return true,
            KeyCode::Left => *x = x.saturating_sub(8),
            KeyCode::Right => *x = x.saturating_add(8),
            KeyCode::Up => *y = y.saturating_sub(3),
            KeyCode::Down => *y = y.saturating_add(3),
            _ => {}
        }
        false
    }
}

pub fn run(dir: &Path) -> io::Result<()> {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() || !frames::private(dir) {
        return Err(io::Error::other(
            "monitor requires a terminal and a private operation directory",
        ));
    }
    let mut status = Status::load(dir)?;
    if !status.alive() {
        return Ok(());
    }
    let mut ready = File::options()
        .create(true)
        .write(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW)
        .open(dir.join("ready"))?;
    if !ready.metadata()?.is_file() || ready.metadata()?.nlink() != 1 {
        return Err(io::ErrorKind::InvalidData.into());
    }
    match ready.try_lock() {
        Ok(()) => {}
        Err(std::fs::TryLockError::WouldBlock) => return Ok(()),
        Err(std::fs::TryLockError::Error(err)) => return Err(err),
    }
    let _signals = InterruptSignals::install()?;
    let _guard = TerminalGuard::enter()?;
    let mut terminal = Terminal::new(CrosstermBackend::new(io::stdout()))?;
    ready.set_len(0)?;
    writeln!(ready, "{}", std::process::id())?;
    let mut view = View::default();
    let mut size = None;
    let mut previous = None;
    let mut navigation = frames::Navigation::default();
    let mut dirty = true;
    while !InterruptSignals::requested() {
        let current = match Status::load(dir) {
            Ok(current) => current,
            Err(e) if e.kind() == io::ErrorKind::NotFound => break,
            Err(e) => return Err(e),
        };
        if current.owner != status.owner || !current.alive() {
            break;
        }
        dirty |= current != status;
        status = current;
        let dimensions = terminal.size()?;
        if size != Some(dimensions) {
            let text = format!(
                "{} {}",
                dimensions.width,
                dimensions.height.saturating_sub(2)
            );
            let _ = frames::replace(dir, "size", text.as_bytes());
            size = Some(dimensions);
            dirty = true;
        }
        let stamp = dir
            .join("frame.json")
            .symlink_metadata()
            .ok()
            .map(|m| (m.ino(), m.mtime(), m.mtime_nsec()));
        if previous != stamp {
            view.frame = Snapshot::load(dir);
            previous = stamp;
            dirty = true;
        }
        if dirty {
            terminal.draw(|f| view.draw(f, &status))?;
            dirty = false;
        }
        if status.state != "running" && !status.hold {
            break;
        }
        if event::poll(Duration::from_millis(100))?
            && let Event::Key(key) = event::read()?
            && key.kind != KeyEventKind::Release
        {
            if key.code == KeyCode::Char('c') && key.modifiers.contains(KeyModifiers::CONTROL) {
                if status.inline && status.state == "running" {
                    frames::replace(dir, "cancel", b"interrupt")?;
                }
                break;
            }
            if !key.modifiers.contains(KeyModifiers::SHIFT)
                && status.state == "running"
                && let Some(frame) = &view.frame
            {
                navigation.send(dir, frame.engine, key.code);
                if matches!(key.code, KeyCode::Up | KeyCode::Down) {
                    continue;
                }
            }
            if view.key(key.code) {
                break;
            }
            dirty = true;
        }
    }
    Ok(())
}
