#[cfg(feature = "historical")]
pub mod conversion;
#[cfg(feature = "historical")]
pub mod merging;
#[cfg(feature = "historical")]
pub mod processing;

#[cfg(feature = "historical")]
pub mod frames;
#[cfg(feature = "historical")]
pub mod observer;

/// Sample live progress out of band. Closing the channel wakes the observer
/// immediately for a final drain. Neither a missing observer nor a renderer
/// failure can turn a committed Engine result into a processing error.
#[cfg(feature = "historical")]
fn observe<T>(mut sample: impl FnMut(bool) + Send, run: impl FnOnce() -> T) -> T {
    use std::{sync::mpsc, thread, time::Duration};

    thread::scope(|scope| {
        let (finish, done) = mpsc::channel::<()>();
        let observer = thread::Builder::new()
            .name("finthesis-monitor".into())
            .spawn_scoped(scope, move || {
                sample(false);
                while let Err(mpsc::RecvTimeoutError::Timeout) =
                    done.recv_timeout(Duration::from_millis(250))
                {
                    sample(false);
                }
                sample(true);
            });
        let result = run();
        drop(finish);
        if let Ok(observer) = observer {
            let _ = observer.join();
        }
        result
    })
}
