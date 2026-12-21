//! Keep diagnostics separate from machine-readable stdout.
pub fn diagnostic(args: std::fmt::Arguments<'_>) {
    eprintln!("{args}");
}
