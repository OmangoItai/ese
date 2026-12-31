//! Make a blocked stdin read cancellable without closing inherited descriptors.
use super::{io, thread, Read, Res};

#[cfg(windows)]
pub(super) struct Wake;
#[cfg(windows)]
pub(super) fn open() -> io::Result<(io::Stdin, Wake)> {
    Ok((io::stdin(), Wake))
}
#[cfg(windows)]
impl Wake {
    pub(super) fn close(self, listener: thread::JoinHandle<()>) -> Res<()> {
        use std::os::windows::io::{AsRawHandle, RawHandle};
        #[link(name = "kernel32")]
        extern "system" {
            fn CancelSynchronousIo(thread: RawHandle) -> i32;
        }
        // If shutdown won the race between checking the flag and starting
        // ReadFile there may be no pending operation yet. Retry only at exit.
        while !listener.is_finished() {
            // SAFETY: the join handle owns a valid thread handle until join.
            let cancelled = unsafe { CancelSynchronousIo(listener.as_raw_handle()) };
            if cancelled != 0 {
                break;
            }
            thread::park_timeout(std::time::Duration::from_millis(1));
        }
        listener
            .join()
            .map_err(|_| "CONTROL_IO join: input thread failed".into())
    }
}

#[cfg(unix)]
use std::os::unix::{
    io::{AsFd, AsRawFd},
    net::UnixStream,
};
#[cfg(unix)]
pub(super) struct Input(std::fs::File, UnixStream);
#[cfg(unix)]
pub(super) struct Wake(UnixStream);
#[cfg(unix)]
pub(super) fn open() -> io::Result<(Input, Wake)> {
    let (signal, listener) = UnixStream::pair()?;
    let input = std::fs::File::from(io::stdin().as_fd().try_clone_to_owned()?);
    Ok((Input(input, listener), Wake(signal)))
}
#[cfg(unix)]
impl Read for Input {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let mut signals = [self.0.as_raw_fd(), self.1.as_raw_fd()].map(|fd| libc::pollfd {
            fd,
            events: libc::POLLIN,
            revents: 0,
        });
        loop {
            // SAFETY: both descriptors are owned by self and poll receives
            // exactly the length of the mutable array.
            let rc = unsafe { libc::poll(signals.as_mut_ptr(), signals.len() as _, -1) };
            if rc >= 0 {
                break;
            }
            let error = io::Error::last_os_error();
            if error.kind() != io::ErrorKind::Interrupted {
                return Err(error);
            }
        }
        if signals[1].revents != 0 {
            return Ok(0);
        }
        self.0.read(buf)
    }
}
#[cfg(unix)]
impl Wake {
    pub(super) fn close(self, listener: thread::JoinHandle<()>) -> Res<()> {
        drop(self.0);
        listener
            .join()
            .map_err(|_| "CONTROL_IO join: input thread failed".into())
    }
}
