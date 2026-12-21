use crate::historical::normalize::ProcessingStatus;
use crate::historical::normalize::progress::ProgressTaskId;
use crate::historical::normalize::session::{
    ProcessingSessionResult, execute_processing_session_reporting_with_progress,
};
use crate::shared::terminal::format::{compact, format_duration, format_speed};
use crate::shared::terminal::guard::TerminalGuard;
use crate::shared::terminal::palette::{
    BG, CYAN, FG, GOLD, GREEN, MUTED, RED, SELECTED, VIOLET, YELLOW,
};
use ratatui::{
    Terminal,
    backend::CrosstermBackend,
    layout::{Constraint, Direction, Layout, Rect},
    style::{Modifier, Style},
    widgets::{Block, Clear, Gauge, Paragraph, Row, Sparkline, Table, TableState},
};
use std::io::Write;
use std::{
    collections::{BTreeMap, VecDeque},
    io::{self, IsTerminal, Stdout},
    sync::Arc,
    thread,
    time::{Duration, Instant},
};
use {
    crate::historical::job::ProcessingJob, crate::historical::normalize::ProcessingConfig,
    crate::historical::normalize::ProcessingResult,
    crate::historical::normalize::execute_processing_job_with_progress,
    crate::historical::normalize::progress::ProcessingProgress,
    crate::historical::normalize::progress::ProgressEvent,
    crate::historical::normalize::progress::ProgressReporter,
    crate::historical::normalize::progress::ProgressState,
};

use crate::shared::terminal::widgets::panel;
use crossterm::event::{self, Event, KeyCode, KeyEventKind, KeyModifiers};
#[path = "processing/state.rs"]
mod state;
use state::*;
#[cfg(test)]
use std::sync::mpsc;
#[path = "processing/view.rs"]
mod view;
use view::render;
pub fn execute_processing_session_with_tui(
    jobs: Vec<ProcessingJob>,
    config: ProcessingConfig,
    retained: &mut Vec<ProcessingResult>,
) -> Result<ProcessingSessionResult, Box<dyn std::error::Error>> {
    let dashboard = ProcessingDashboard::new_session(&jobs, &config);
    execute_session_dashboard(dashboard, config, None, retained, move |_| Ok(jobs))
}

/// Resolve physical sources on the worker after the dashboard owns the terminal.
pub fn execute_prepared_session_with_tui<F>(
    batch: &crate::historical::config::PreparedBatch,
    config: ProcessingConfig,
    diagnostics: Option<&std::path::Path>,
    retained: &mut Vec<ProcessingResult>,
    prepare: F,
) -> Result<ProcessingSessionResult, Box<dyn std::error::Error>>
where
    F: FnOnce(&ProgressReporter) -> crate::shared::error::Result<Vec<ProcessingJob>>
        + Send
        + 'static,
{
    let dashboard = ProcessingDashboard::new_prepared(batch, &config);
    execute_session_dashboard(dashboard, config, diagnostics, retained, prepare)
}

fn execute_session_dashboard<F>(
    mut dashboard: ProcessingDashboard,
    config: ProcessingConfig,
    diagnostics: Option<&std::path::Path>,
    retained: &mut Vec<ProcessingResult>,
    prepare: F,
) -> Result<ProcessingSessionResult, Box<dyn std::error::Error>>
where
    F: FnOnce(&ProgressReporter) -> crate::shared::error::Result<Vec<ProcessingJob>>
        + Send
        + 'static,
{
    let reporter = ProgressReporter::coalesced();
    let progress_state = reporter.state();
    // Exactly the same single-job/session split as the noninteractive CLI.
    // In particular, keep completed jobs if a later operation errors.
    let execute = move || {
        let mut jobs_reported = Vec::new();
        let result = prepare(&reporter).and_then(|jobs| {
            if let [job] = jobs.as_slice() {
                let result = execute_processing_job_with_progress(job, &config, &reporter)?;
                Ok(ProcessingSessionResult {
                    jobs: vec![result],
                    total_tasks: job.tasks.len(),
                })
            } else {
                execute_processing_session_reporting_with_progress(
                    &jobs,
                    &config,
                    &reporter,
                    &mut |job| jobs_reported.push(job.clone()),
                )
            }
        });
        if result.is_err() {
            reporter.finished(false);
        }
        (result, jobs_reported)
    };
    if super::frames::enabled() {
        let (result, partial) = super::observe(
            |finished| {
                loop {
                    for event in progress_state.take_events(256) {
                        dashboard.handle_event(event);
                    }
                    if !finished || !progress_state.has_pending_events() {
                        break;
                    }
                }
                let keys = super::frames::keys();
                super::frames::publish(|frame| {
                    for key in keys {
                        handle_key(&mut dashboard, key, frame.area().height);
                    }
                    dashboard.update_snapshots(&progress_state);
                    render(frame, &mut dashboard);
                });
            },
            execute,
        );
        if result.is_err() {
            retained.extend(partial);
        }
        return Ok(result?);
    }
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        return Err("processing TUI requires an interactive terminal".into());
    }

    // Initialize terminal before launching processing.
    use crate::historical::normalize::progress::log::{DashboardLog, diagnostic};
    // A managed log is optional. Fall back to the standalone temporary log.
    let log = match diagnostics {
        Some(path) => DashboardLog::enter_managed(path).ok(),
        None => Some(DashboardLog::enter()?),
    };
    let _signals = crate::shared::terminal::interrupt::InterruptSignals::install()?;
    let guard = TerminalGuard::enter()?;

    let backend = CrosstermBackend::new(io::stdout());

    let mut terminal = match Terminal::new(backend) {
        Ok(terminal) => terminal,
        Err(error) => {
            drop(guard);
            return Err(Box::new(error));
        }
    };

    // Initialize dashboard with every job and task.
    if let Some(log) = &log {
        dashboard.log_path = Some(log.path.display().to_string());
        dashboard
            .activity
            .push_back(format!("Diagnostics: {}", log.path.display()));
    }

    let worker = thread::spawn(execute);
    // Display live processing statistics.
    let dashboard_result = run_dashboard(&mut terminal, &mut dashboard, &progress_state, &worker);

    drop(terminal);
    drop(guard);
    let report_fallback_log = || {
        if let (Some(expected), Some(log)) = (diagnostics, &log)
            && log.path != expected
        {
            eprintln!("Normalization diagnostics: {}", log.path.display());
        }
    };
    if let Err(error) = dashboard_result {
        if error.kind() == io::ErrorKind::Interrupted {
            // The foreground CLI exits immediately, stopping its worker without
            // removing staging or published outputs.
            report_fallback_log();
            return Err(Box::new(error));
        }
        if diagnostics.is_some() {
            diagnostic(format_args!(
                "Dashboard stopped: {error}; waiting for processing to finish"
            ));
        } else {
            eprintln!("Dashboard stopped: {error}; waiting for processing to finish");
        }
    }
    let (processing_result, partial) = worker
        .join()
        .map_err(|_| "processing session thread panicked")?;
    if processing_result.is_err() {
        retained.extend(partial);
    }
    loop {
        let events = progress_state.take_events(256);
        if events.is_empty() {
            break;
        }
        for event in events {
            dashboard.handle_event(event);
        }
    }
    dashboard.update_snapshots(&progress_state);
    dashboard.ended.get_or_insert_with(Instant::now);

    if diagnostics.is_none()
        && let Some(log) = &log
    {
        eprintln!("Normalization diagnostics: {}", log.path.display());
    }

    let result = processing_result
        .map_err(Into::<Box<dyn std::error::Error>>::into)
        .inspect_err(|_| report_fallback_log())?;
    if result
        .jobs
        .iter()
        .any(|job| job.status != ProcessingStatus::Complete)
    {
        report_fallback_log();
    }

    if diagnostics.is_none() {
        dashboard.reconcile_results(&result.jobs);
        print_session_summary(&dashboard, &result);
        print_output_summary(&dashboard, &result.jobs);
    }

    Ok(result)
}

// -----------------------------------------------------------------------------
// Multi-job session summary
// -----------------------------------------------------------------------------

fn print_session_summary(dashboard: &ProcessingDashboard, result: &ProcessingSessionResult) {
    let completed_jobs = result
        .jobs
        .iter()
        .filter(|job| job.status == ProcessingStatus::Complete)
        .count();

    let failed_jobs = result.jobs.len() - completed_jobs;

    let mut stderr = io::stderr().lock();

    let _ = writeln!(stderr);
    let status = if failed_jobs == 0 {
        "COMPLETE"
    } else {
        "FAILED"
    };
    let _ = writeln!(stderr, "FINTHESIS — PROCESSING SESSION {status}");

    let _ = writeln!(stderr, "{}", "─".repeat(60));

    let _ = writeln!(stderr, "Jobs              {}", result.jobs.len(),);

    let _ = writeln!(stderr, "Jobs completed    {}", completed_jobs,);

    let _ = writeln!(stderr, "Jobs failed       {}", failed_jobs,);

    let _ = writeln!(stderr, "Total tasks       {}", result.total_tasks,);

    let _ = writeln!(stderr, "Tasks completed   {}", dashboard.completed_tasks(),);

    let _ = writeln!(stderr, "Tasks failed      {}", dashboard.failed_tasks(),);
    let _ = writeln!(stderr, "Tasks skipped     {}", dashboard.skipped_tasks());
    let _ = writeln!(stderr, "Tasks stopped     {}", dashboard.stopped_tasks());
    let _ = writeln!(stderr, "Tasks not run     {}", dashboard.not_run_tasks());
    let _ = writeln!(
        stderr,
        "Streams failed    {}",
        dashboard.stream_failures.len()
    );

    let _ = writeln!(
        stderr,
        "Records read      {}",
        dashboard.total_records_read(),
    );

    let _ = writeln!(
        stderr,
        "Events written    {}",
        result
            .jobs
            .iter()
            .fold(0u64, |total, job| total.saturating_add(job.events_written)),
    );

    let _ = writeln!(
        stderr,
        "Records rejected  {}",
        dashboard.total_records_rejected(),
    );

    let _ = writeln!(
        stderr,
        "Elapsed           {}",
        format_duration(dashboard.elapsed()),
    );

    let _ = writeln!(stderr, "{}", "─".repeat(60));
    let _ = writeln!(stderr);
}
fn handle_key(d: &mut ProcessingDashboard, key: KeyCode, height: u16) {
    match key {
        KeyCode::Char('?') => d.help = !d.help,
        KeyCode::Char('a') => d.next_active(),
        KeyCode::Esc => {
            d.help = false;
            d.detail = false;
        }
        KeyCode::Char('d' | 'D') | KeyCode::Tab | KeyCode::Enter => {
            d.detail = !d.detail;
            d.detail_scroll = 0;
        }
        code if d.detail => match code {
            KeyCode::Down => d.detail_scroll = d.detail_scroll.saturating_add(1),
            KeyCode::Up => d.detail_scroll = d.detail_scroll.saturating_sub(1),
            KeyCode::PageDown => d.detail_scroll = d.detail_scroll.saturating_add(10),
            KeyCode::PageUp => d.detail_scroll = d.detail_scroll.saturating_sub(10),
            KeyCode::Home => d.detail_scroll = 0,
            _ => {}
        },
        code => d.navigate(code, height.saturating_sub(14).max(1) as usize),
    }
}

fn run_dashboard<T: Send>(
    terminal: &mut Terminal<CrosstermBackend<Stdout>>,
    d: &mut ProcessingDashboard,
    state: &Arc<ProgressState>,
    worker: &thread::JoinHandle<T>,
) -> io::Result<()> {
    loop {
        if crate::shared::terminal::interrupt::InterruptSignals::requested() {
            return Err(io::Error::new(
                io::ErrorKind::Interrupted,
                "normalization cancelled",
            ));
        }
        if TerminalGuard::interrupted_by_panic() {
            return Err(io::Error::other("processing panicked; terminal restored"));
        }
        for event in state.take_events(256) {
            d.handle_event(event);
        }
        d.update_snapshots(state);
        terminal.draw(|f| render(f, d))?;
        if worker.is_finished() && !state.has_pending_events() {
            d.update_snapshots(state);
            if !d.finished {
                d.handle_event(ProgressEvent::Finished { success: false });
            }
            terminal.draw(|f| render(f, d))?;
            break;
        }
        if event::poll(Duration::from_millis(100))?
            && let Event::Key(key) = event::read()?
            && key.kind == KeyEventKind::Press
        {
            if key.code == KeyCode::Char('c') && key.modifiers.contains(KeyModifiers::CONTROL) {
                return Err(io::Error::new(
                    io::ErrorKind::Interrupted,
                    "normalization cancelled",
                ));
            }
            handle_key(d, key.code, terminal.size()?.height);
        }
    }
    Ok(())
}

fn print_output_summary(d: &ProcessingDashboard, results: &[ProcessingResult]) {
    for path in d.published.values() {
        eprintln!("Published manifest: {path}");
    }
    for result in results {
        if let Some(failure) = &result.failure {
            eprintln!("Job {} failed: {}", result.job_id.0, failure.message);
        }
        if let Some(path) = &result.failure_report_path {
            eprintln!("Failure context / partial output status: {path}");
        }
        if let Some(path) = &result.manifest_path {
            eprintln!("Manifest: {path}");
        }
    }
}

#[cfg(test)]
#[path = "processing/tests.rs"]
mod tests;
