use finthesis_engine::historical::{
    clean,
    config::wire,
    normalize::manifest::{RawInputs, fingerprints, registration},
};
use std::{
    fs,
    path::{Path, PathBuf},
};

use clap::{ArgGroup, Parser};

use {
    finthesis_engine::historical::config::{
        FormatCatalog, load_normalization_job, read_prepared_batch,
    },
    finthesis_engine::historical::job::ProcessingJob,
    finthesis_engine::historical::normalize::ProcessingConfig,
    finthesis_engine::historical::normalize::config::{
        DEFAULT_NORMALIZE_CONFIG, DEFAULT_PROFILES_ROOT, resolve_path,
    },
    finthesis_engine::historical::normalize::execute_processing_job,
    finthesis_engine::historical::normalize::load_processing_config,
    finthesis_engine::historical::normalize::session::execute_processing_session_reporting,
    finthesis_engine::historical::normalize::{
        ProcessingResult, ProcessingStatus,
        response::{NormalizationError, NormalizationResponse},
    },
};

#[cfg(feature = "monitor-tui")]
use finthesis_engine::tui::processing::{
    execute_prepared_session_with_tui, execute_processing_session_with_tui,
};

#[derive(Debug, Parser)]
#[command(name = "finthesis-normalize")]
#[command(group(
    ArgGroup::new("input")
        .required(true)
        .args([
            "batch",
            "job",
            "jobs_dir",
            "validate_profiles",
            "validate_batch",
            "validate_dataset",
            "verify_sha256",
            "resolve_batch",
            "protocol",
            "runtime_settings",
            "runtime_schema",
            "inspect_source",
            "clean_source",
        ])
))]
struct Args {
    /// Read a user's own file and suggest what it holds, without changing it.
    #[arg(long)]
    inspect_source: Option<PathBuf>,
    /// Convert a user's own file into the standard file Normalize reads.
    #[arg(long)]
    clean_source: Option<PathBuf>,
    /// Resolve profiles and bounded archive family identities without normalizing.
    #[arg(long)]
    resolve_batch: Option<PathBuf>,
    /// Validate committed manifest and resolved-job semantics without processing.
    #[arg(long)]
    validate_dataset: Option<PathBuf>,
    /// Return versioned registration evidence for committed outputs.
    #[arg(long)]
    registration_evidence: bool,
    /// Verify only this manifest-relative primary file and its reconstruction evidence. Repeatable.
    #[arg(long, requires = "validate_dataset")]
    primary_file: Vec<String>,
    /// Verify exact raw archive digests keyed by job and absolute path.
    #[arg(long, requires = "raw_root")]
    raw_pins: Option<PathBuf>,
    /// Constrain explicit raw verification to this managed directory.
    #[arg(long)]
    raw_root: Option<PathBuf>,
    /// Compare a bounded selection of committed files with caller-supplied fingerprints.
    #[arg(long)]
    verify_sha256: Option<PathBuf>,
    /// Report the nonexecuting orchestration protocol.
    #[arg(long)]
    protocol: bool,
    /// Compile a historical configuration root's profile catalogue without processing.
    #[arg(long)]
    validate_profiles: Option<PathBuf>,
    /// Validate a prepared batch. Only explicit --raw-pins opens archives.
    #[arg(long)]
    validate_batch: Option<PathBuf>,
    /// Execute a schema-version-4 prepared normalization batch.
    #[arg(long)]
    batch: Option<PathBuf>,
    /// Execute one processing job.
    #[arg(long, conflicts_with = "jobs_dir")]
    job: Option<PathBuf>,

    /// Execute all processing jobs in a directory.
    #[arg(long, conflicts_with = "job")]
    jobs_dir: Option<PathBuf>,

    /// Print the supported normalization runtime field schema.
    #[arg(long)]
    runtime_schema: bool,

    /// Validate and print effective normalization runtime settings.
    #[arg(long)]
    runtime_settings: Option<PathBuf>,

    /// Historical configuration root containing the effective profiles catalogue.
    #[arg(long)]
    profiles_root: Option<PathBuf>,

    /// Global processing configuration.
    #[arg(long, default_value = DEFAULT_NORMALIZE_CONFIG)]
    config: PathBuf,

    /// Project root used to resolve processing configuration.
    #[arg(long)]
    project_root: Option<PathBuf>,

    /// Write the authoritative execution response to a fresh file.
    #[arg(long, requires = "batch")]
    result_file: Option<PathBuf>,

    /// Leave final presentation to Forge and retain the result-file protocol.
    #[arg(long, requires = "result_file")]
    managed_output: bool,

    /// Redirect dataset and staging outputs to a separate directory.
    #[arg(long)]
    output_root: Option<PathBuf>,

    /// Display live processing statistics.
    #[cfg(feature = "monitor-tui")]
    #[arg(long)]
    tui: bool,
}

// -----------------------------------------------------------------------------
// Path resolution
// -----------------------------------------------------------------------------

// -----------------------------------------------------------------------------
// Load processing jobs
// -----------------------------------------------------------------------------

fn load_jobs(
    directory: &Path,
    root: &Path,
    catalog: &FormatCatalog,
    config: &ProcessingConfig,
) -> Result<Vec<ProcessingJob>, Box<dyn std::error::Error>> {
    let mut paths = fs::read_dir(directory)?
        .map(|entry| entry.map(|entry| entry.path()))
        .collect::<Result<Vec<_>, _>>()?;

    paths.retain(|path| {
        path.is_file()
            && path
                .extension()
                .is_some_and(|extension| extension == "json")
    });

    paths.sort();

    let mut jobs = Vec::with_capacity(paths.len());

    for path in paths {
        jobs.push(load_normalization_job(&path, catalog, config, root)?);
    }

    if jobs.is_empty() {
        return Err(format!("no processing jobs found in {}", directory.display(),).into());
    }

    Ok(jobs)
}

// -----------------------------------------------------------------------------
// Redirect output paths for safe testing
// -----------------------------------------------------------------------------

fn redirect_outputs(
    jobs: &mut [ProcessingJob],
    output_root: &Path,
) -> Result<(), Box<dyn std::error::Error>> {
    // Refuse to reuse an existing output root.
    if output_root.exists() {
        return Err(format!("output root already exists: {}", output_root.display(),).into());
    }

    for job in jobs {
        let dataset = format!("dataset-{}", job.dataset_id.0);

        job.output.dataset_path = output_root.join("processed").join(&dataset);

        job.output.staging_path = output_root.join("staging").join(&dataset);
    }

    Ok(())
}

// -----------------------------------------------------------------------------
// CLI
// -----------------------------------------------------------------------------

fn bind_submission(jobs: &mut [ProcessingJob], fingerprint: &str) {
    for task in jobs.iter_mut().flat_map(|job| &mut job.tasks) {
        task.raw_schema[wire::SUBMISSION_SHA256] = serde_json::json!(fingerprint);
    }
}

fn workspace(args: &Args) -> std::io::Result<PathBuf> {
    finthesis_engine::shared::workspace::resolve(
        args.project_root.as_deref(),
        &std::env::current_dir()?,
    )
}

fn execute(
    args: &Args,
    run_id: &mut Option<String>,
    total: &mut usize,
    results: &mut Vec<ProcessingResult>,
    raw: &mut Option<RawInputs>,
) -> Result<(), Box<dyn std::error::Error>> {
    let root = workspace(args)?;
    // Identify batch/run before configuration failure, without opening sources.
    let submission_sha256 = args
        .batch
        .as_deref()
        .map(|path| {
            finthesis_engine::historical::normalize::manifest::file_sha256(&resolve_path(
                &root, path,
            ))
        })
        .transpose()?;
    let batch = args
        .batch
        .as_ref()
        .map(|p| read_prepared_batch(p, &root))
        .transpose()?;
    if let (Some(path), Some(fingerprint)) = (&args.batch, &submission_sha256)
        && finthesis_engine::historical::normalize::manifest::file_sha256(&resolve_path(
            &root, path,
        ))? != *fingerprint
    {
        return Err("prepared submission changed during parsing".into());
    }
    if let Some(batch) = &batch {
        *run_id = Some(batch.run_id.clone());
        *total = batch
            .jobs
            .iter()
            .filter(|job| !job.tasks.is_empty())
            .count();
    }
    if let (Some(batch), Some(pins), Some(raw_root)) = (&batch, &args.raw_pins, &args.raw_root) {
        *raw = Some(RawInputs::verify(batch, &root, raw_root, pins)?);
    }
    let config = load_processing_config(resolve_path(&root, &args.config), &root)?;
    let catalog = FormatCatalog::load(
        args.profiles_root
            .clone()
            .unwrap_or_else(|| root.join(DEFAULT_PROFILES_ROOT)),
    )?;
    #[cfg(feature = "monitor-tui")]
    if (args.tui || finthesis_engine::tui::frames::enabled())
        && let Some(batch) = batch.as_ref()
    {
        let prepared = batch.clone();
        let preparation_config = config.clone();
        let fingerprint = submission_sha256
            .clone()
            .expect("prepared batch fingerprint");
        let output_root = args
            .output_root
            .as_ref()
            .map(|path| resolve_path(&root, path));
        let diagnostics = args.managed_output.then(|| {
            args.result_file
                .as_ref()
                .expect("managed result file")
                .with_file_name("engine-tui.log")
        });
        let result = execute_prepared_session_with_tui(
            batch,
            config,
            diagnostics.as_deref(),
            results,
            move |reporter| {
                let mut jobs = prepared.resolve_jobs_with_progress(
                    &catalog,
                    &preparation_config,
                    &root,
                    reporter,
                )?;
                bind_submission(&mut jobs, &fingerprint);
                if let Some(path) = output_root {
                    redirect_outputs(&mut jobs, &path).map_err(|error| {
                        finthesis_engine::shared::error::FinThesisError::InvalidConfiguration(
                            error.to_string(),
                        )
                    })?;
                }
                Ok(jobs)
            },
        )?;
        *total = result.jobs.len();
        results.extend(result.jobs);
        return Ok(());
    }
    let mut jobs = if let Some(batch) = batch {
        batch.resolve_jobs(&catalog, &config, &root)?
    } else if let Some(path) = &args.job {
        vec![load_normalization_job(
            resolve_path(&root, path),
            &catalog,
            &config,
            &root,
        )?]
    } else {
        load_jobs(
            &resolve_path(&root, args.jobs_dir.as_ref().expect("validated input mode")),
            &root,
            &catalog,
            &config,
        )?
    };
    if let Some(fingerprint) = &submission_sha256 {
        bind_submission(&mut jobs, fingerprint);
    }
    *total = jobs.len();
    if let Some(path) = &args.output_root {
        redirect_outputs(&mut jobs, &resolve_path(&root, path))?;
    }
    #[cfg(feature = "monitor-tui")]
    if args.tui || finthesis_engine::tui::frames::enabled() {
        let session = execute_processing_session_with_tui(jobs, config, results)?;
        results.extend(session.jobs);
        return Ok(());
    }
    if jobs.len() == 1 {
        results.push(execute_processing_job(&jobs[0], &config)?);
    } else {
        execute_processing_session_reporting(&jobs, &config, &mut |r| results.push(r.clone()))?;
    }
    Ok(())
}

// -----------------------------------------------------------------------------

/// Read one request file and print one JSON answer, so refusals stay structured.
fn clean_step(
    path: &Path,
    run: impl Fn(&clean::Request) -> clean::Result<serde_json::Result<serde_json::Value>>,
) -> std::process::ExitCode {
    let result = fs::read(path)
        .map_err(|error| clean::CleanError::new("request", error.to_string()))
        .and_then(|bytes| {
            serde_json::from_slice::<clean::Request>(&bytes)
                .map_err(|error| clean::CleanError::new("request", error.to_string()))
        })
        .and_then(|request| run(&request))
        .and_then(|value| value.map_err(|error| clean::CleanError::new("io", error.to_string())));
    match result {
        Ok(value) => {
            println!("{value}");
            std::process::ExitCode::SUCCESS
        }
        Err(error) => {
            println!("{}", serde_json::json!({ "error": error }));
            std::process::ExitCode::from(2)
        }
    }
}

fn main() -> std::process::ExitCode {
    #[cfg(feature = "monitor-tui")]
    {
        let mut args = std::env::args_os().skip(1);
        if args.next().is_some_and(|arg| arg == "--observe") {
            let (Some(directory), None) = (args.next(), args.next()) else {
                eprintln!("Usage: finthesis-normalize --observe DIRECTORY");
                return std::process::ExitCode::FAILURE;
            };
            return match finthesis_engine::tui::observer::run(Path::new(&directory)) {
                Ok(()) => std::process::ExitCode::SUCCESS,
                Err(error) => {
                    eprintln!("Monitor unavailable: {error}");
                    std::process::ExitCode::FAILURE
                }
            };
        }
    }
    let args = Args::parse();
    if let Some(path) = &args.inspect_source {
        return clean_step(path, |request| {
            clean::inspect(request).map(serde_json::to_value)
        });
    }
    if let Some(path) = &args.clean_source {
        return clean_step(path, |request| {
            clean::clean(request).map(serde_json::to_value)
        });
    }
    if (args.raw_pins.is_some()
        && args.batch.is_none()
        && args.validate_batch.is_none()
        && args.resolve_batch.is_none())
        || (args.raw_root.is_some() && args.validate_dataset.is_none() && args.raw_pins.is_none())
        || (args.registration_evidence && args.validate_dataset.is_none() && args.batch.is_none())
    {
        eprintln!(
            "Use --raw-pins and --raw-root with a batch, or --raw-root alone with --validate-dataset. Registration evidence requires --batch or --validate-dataset."
        );
        return std::process::ExitCode::FAILURE;
    }
    if args.protocol
        || args.verify_sha256.is_some()
        || args.validate_profiles.is_some()
        || args.runtime_settings.is_some()
        || args.runtime_schema
        || args.validate_batch.is_some()
        || args.validate_dataset.is_some()
        || args.resolve_batch.is_some()
    {
        let result = (|| -> Result<serde_json::Value, Box<dyn std::error::Error>> {
            if let Some(path) = &args.verify_sha256 {
                return Ok(fingerprints::verify(path)?);
            }
            if args.protocol {
                return Ok(
                    serde_json::json!({"schema_version":1,"kind":"forge_engine_protocol","registration_version":1,"batch_schema_versions":[4],"result_file":true,"managed_output":true,"runtime_schema":true,"profile_schema_versions":[2]}),
                );
            }
            if let Some(path) = &args.validate_dataset {
                let evidence =
                    registration::validate(path, &args.primary_file, args.raw_root.as_deref())?;
                if args.registration_evidence {
                    return Ok(evidence);
                }
                return Ok(
                    serde_json::json!({"schema_version":1,"kind":"dataset_validation","status":"valid"}),
                );
            }
            if args.runtime_schema {
                return Ok(finthesis_engine::shared::historical::config::runtime_schema());
            }
            if let Some(path) = &args.runtime_settings {
                let config = load_processing_config(path, workspace(&args)?)?;
                return Ok(serde_json::to_value(config)?);
            }
            if let Some(path) = &args.validate_profiles {
                let catalog = FormatCatalog::load(path)?;
                return Ok(
                    serde_json::json!({"schema_version":1,"kind":"profile_validation","profiles":catalog.profiles().map(|p| serde_json::json!({"id":p.definition.id,"fingerprint":p.fingerprint,"unsupported_reason":p.definition.unsupported_reason,"format_code":p.definition.format_code})).collect::<Vec<_>>()}),
                );
            }
            let root = workspace(&args)?;
            let batch = read_prepared_batch(
                args.validate_batch
                    .as_ref()
                    .or(args.resolve_batch.as_ref())
                    .unwrap(),
                &root,
            )?;
            let config = load_processing_config(resolve_path(&root, &args.config), &root)?;
            let catalog = FormatCatalog::load(
                args.profiles_root
                    .clone()
                    .unwrap_or_else(|| root.join(DEFAULT_PROFILES_ROOT)),
            )?;
            let raw = args
                .raw_pins
                .as_deref()
                .zip(args.raw_root.as_deref())
                .map(|(pins, raw_root)| RawInputs::verify(&batch, &root, raw_root, pins))
                .transpose()?;
            if args.resolve_batch.is_some() {
                let jobs = batch.resolve_jobs(&catalog, &config, &root)?;
                if let Some(raw) = &raw {
                    raw.check_unchanged()?;
                }
                let mut instruments = std::collections::BTreeMap::new();
                let mut members = Vec::new();
                for task in jobs.iter().flat_map(|job| &job.tasks) {
                    instruments.insert(
                        task.instrument_id,
                        task.raw_schema[wire::SOURCE]["instrument"].clone(),
                    );
                    members.push(serde_json::json!({"symbol":task.symbol,"instrument_id":task.instrument_id,"archive_member":task.archive_member}));
                }
                return Ok(
                    serde_json::json!({"schema_version":1,"kind":"normalization_resolution","instrument_namespace":batch.instrument_namespace,"instruments":instruments.into_values().collect::<Vec<_>>(),"members":members,"normalization_executed":false}),
                );
            }
            // Concrete resolution uses the same compiler as execution and never
            // opens archives. Family discovery is deferred to actual execution.
            for job in &batch.jobs {
                let mut concrete = job.clone();
                concrete.tasks.retain(|task| task.scope.is_none());
                if !concrete.tasks.is_empty() {
                    batch.resolve_job(&concrete, &catalog, &config, &root)?;
                }
            }
            Ok(
                serde_json::json!({"schema_version":1,"kind":"batch_validation","status":"valid","run_id":batch.run_id,"level":if raw.is_some() { "production parser, metadata and archive fingerprints" } else { "production parser and metadata; archives not opened" }}),
            )
        })();
        return match result {
            Ok(value) => {
                println!("{value}");
                std::process::ExitCode::SUCCESS
            }
            Err(error) => {
                eprintln!("Validation failed: {error}");
                std::process::ExitCode::FAILURE
            }
        };
    }
    let mut run_id = None;
    let mut total = 0;
    let mut jobs = vec![];
    let mut raw = None;
    let mut execution = execute(&args, &mut run_id, &mut total, &mut jobs, &mut raw);
    let mut registrations = std::collections::BTreeMap::new();
    if let Some(raw) = &raw
        && let Err(error) = raw.check_unchanged()
    {
        execution = Err(error.into());
    } else if args.registration_evidence {
        for job in jobs
            .iter()
            .filter(|job| job.status == ProcessingStatus::Complete)
        {
            match registration::committed(job, raw.as_ref()) {
                Ok(value) => {
                    registrations.insert(job.job_id.0, value);
                }
                Err(error) => {
                    execution = execution.and(Err(error));
                }
            }
        }
    }
    let interrupted = execution
        .as_ref()
        .err()
        .and_then(|error| error.downcast_ref::<std::io::Error>())
        .is_some_and(|error| error.kind() == std::io::ErrorKind::Interrupted);
    let error = execution.err().map(|e| {
        if !args.managed_output {
            eprintln!("Normalization failed: {e}");
        }
        NormalizationError::from_error(e.as_ref())
    });
    let mut response = NormalizationResponse::new(run_id, total, jobs, error);
    for job in &mut response.jobs {
        job.registration_evidence = registrations.remove(&job.job_id.0);
    }
    let success = response.status == ProcessingStatus::Complete;
    if let Err(error) = write_result(&args, &response) {
        eprintln!("cannot persist normalization response: {error}");
        return std::process::ExitCode::FAILURE;
    }
    if interrupted {
        std::process::ExitCode::from(130)
    } else if success {
        std::process::ExitCode::SUCCESS
    } else {
        std::process::ExitCode::FAILURE
    }
}

/// Stream potentially large inventories without constructing another JSON copy.
fn write_result(args: &Args, response: &NormalizationResponse) -> std::io::Result<()> {
    use std::io::{BufWriter, Write};
    let write = |target: &mut dyn Write| -> std::io::Result<()> {
        let mut writer = BufWriter::new(target);
        serde_json::to_writer(&mut writer, response)?;
        writer.write_all(b"\n")?;
        writer.flush()
    };
    if let Some(path) = &args.result_file {
        let mut file = fs::File::create_new(path)?;
        write(&mut file)?;
        file.sync_all()?;
        fs::File::open(
            path.parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or(Path::new(".")),
        )?
        .sync_all()?;
    }
    if !args.managed_output {
        write(&mut std::io::stdout().lock())?;
    }
    Ok(())
}

#[cfg(test)]
mod runtime_cli_tests {
    use super::*;
    use tempfile::TempDir;

    const EXAMPLE: &str =
        include_str!("../../tests/historical/fixtures/normalize-job-v3.example.json");
    const RUNTIME: &str = include_str!("../shared/historical/config/fixtures/runtime.toml");

    #[test]
    fn family_resolution_is_an_exclusive_nonprocessing_input() {
        let args =
            Args::try_parse_from(["finthesis-normalize", "--resolve-batch", "batch.json"]).unwrap();
        assert_eq!(args.resolve_batch, Some(PathBuf::from("batch.json")));
        assert!(args.batch.is_none() && args.job.is_none());
        assert!(
            Args::try_parse_from([
                "finthesis-normalize",
                "--resolve-batch",
                "batch.json",
                "--job",
                "job.json",
            ])
            .is_err()
        );
    }

    #[test]
    fn cli_defaults_and_job_directory_loading_are_configuration_only() {
        let args = Args::try_parse_from(["finthesis-normalize", "--job", "job.json"]).unwrap();
        assert_eq!(args.config, PathBuf::from(DEFAULT_NORMALIZE_CONFIG));
        assert!(
            Args::try_parse_from(["finthesis-normalize", "--job", "one", "--jobs-dir", "many"])
                .is_err()
        );
        let root = TempDir::new().unwrap();
        let directory = root.path().join("jobs");
        fs::create_dir(&directory).unwrap();
        fs::write(root.path().join("runtime.toml"), RUNTIME).unwrap();
        let config = load_processing_config("runtime.toml", root.path()).unwrap();
        let catalog = FormatCatalog::load(
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../data/.config/engine/normalize"),
        )
        .unwrap();
        assert!(load_jobs(&directory, root.path(), &catalog, &config).is_err());
        fs::write(directory.join("b.json"), EXAMPLE).unwrap();
        let mut other: serde_json::Value = serde_json::from_str(EXAMPLE).unwrap();
        other["job_id"] = 1000.into();
        fs::write(
            directory.join("a.json"),
            serde_json::to_vec(&other).unwrap(),
        )
        .unwrap();
        fs::write(directory.join("ignored.txt"), "not JSON").unwrap();
        let jobs = load_jobs(&directory, root.path(), &catalog, &config).unwrap();
        assert_eq!(jobs.len(), 2);
        assert_eq!(jobs[0].job_id.0, 1000);
        for job in jobs {
            assert_eq!(job.resources, config.resources);
            assert_eq!(job.integrity_policy, config.integrity_policy);
            assert_eq!(
                job.tasks[0].input_path,
                root.path().join("data/raw/BTCUSDT.csv.gz")
            );
            assert!(!job.output.staging_path.exists());
        }
    }
}
