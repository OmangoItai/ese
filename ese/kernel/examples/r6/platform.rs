//! Windows R6.1 process and physical memory samples in bytes.
use serde::Serialize;
use std::{io, path::Path};

#[derive(Serialize)]
pub struct Sample {
    pub private_bytes: i64,
    pub working_set_bytes: u64,
    pub available_bytes: u64,
}

#[cfg(windows)]
mod windows {
    use super::*;
    use std::{ffi::c_void, fs::File, os::windows::io::AsRawHandle, ptr, sync::OnceLock};

    // PROCESS_MEMORY_COUNTERS_EX and MEMORYSTATUSEX in Windows SDK order.
    #[repr(C)]
    #[derive(Default)]
    struct Counters {
        cb: u32,
        faults: u32,
        peak_ws: usize,
        ws: usize,
        quotas_and_pagefile: [usize; 6],
        private: usize,
    }
    #[repr(C)]
    #[derive(Default)]
    struct Physical {
        cb: u32,
        load: u32,
        total: u64,
        available: u64,
        rest: [u64; 5],
    }
    type Handle = *mut c_void;
    #[link(name = "kernel32")]
    extern "system" {
        fn K32GetProcessMemoryInfo(process: Handle, info: *mut Counters, size: u32) -> i32;
        fn GlobalMemoryStatusEx(status: *mut Physical) -> i32;
        fn CreateFileMappingW(
            file: Handle,
            security: Handle,
            protect: u32,
            high: u32,
            low: u32,
            name: *const u16,
        ) -> Handle;
        fn MapViewOfFile(handle: Handle, access: u32, high: u32, low: u32, len: usize) -> Handle;
        fn CloseHandle(handle: Handle) -> i32;
    }
    pub fn sample() -> io::Result<Sample> {
        let mut p = Physical {
            cb: size_of::<Physical>() as u32,
            ..Default::default()
        };
        let mut c = Counters {
            cb: size_of::<Counters>() as u32,
            ..Default::default()
        };
        // The current-process pseudo-handle is -1. No process lookup per tick.
        unsafe {
            if K32GetProcessMemoryInfo(-1_isize as Handle, &mut c, c.cb) == 0
                || GlobalMemoryStatusEx(&mut p) == 0
            {
                return Err(io::Error::last_os_error());
            }
        }
        Ok(Sample {
            private_bytes: c.private as i64,
            working_set_bytes: c.ws as u64,
            available_bytes: p.available,
        })
    }

    // One mapping for the lifetime of the process. Only the scheduling thread
    // publishes phases. The watchdog reads the file after the process exits.
    static PHASE: OnceLock<usize> = OnceLock::new();
    pub fn init(path: &Path) -> io::Result<()> {
        let file = File::options()
            .create_new(true)
            .write(true)
            .read(true)
            .open(path)?;
        file.set_len(32)?;
        unsafe {
            let handle =
                CreateFileMappingW(file.as_raw_handle(), ptr::null_mut(), 4, 0, 32, ptr::null());
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }
            let view = MapViewOfFile(handle, 2, 0, 0, 32);
            let error = io::Error::last_os_error();
            CloseHandle(handle);
            if view.is_null() {
                return Err(error);
            }
            PHASE
                .set(view as usize)
                .map_err(|_| io::Error::other("duplicate phase map"))?;
        }
        Ok(())
    }
    pub fn phase(name: &str) {
        let Some(&addr) = PHASE.get() else { return };
        let mut line = [b' '; 32];
        let label = if name.is_ascii() { name } else { "publish" };
        line[..label.len()].copy_from_slice(label.as_bytes());
        // Atomic byte writes also tolerate a concurrent diagnostic callback.
        for (i, b) in line.iter().enumerate() {
            use std::sync::atomic::{AtomicU8, Ordering};
            unsafe {
                AtomicU8::from_ptr((addr + i) as *mut u8).store(*b, Ordering::Relaxed);
            }
        }
    }
}

#[cfg(windows)]
pub use windows::{init, phase, sample};
#[cfg(not(windows))]
pub fn init(_: &Path) -> io::Result<()> {
    Err(io::Error::other("R6.1 requires Windows"))
}
#[cfg(not(windows))]
pub fn sample() -> io::Result<Sample> {
    Err(io::Error::other("R6.1 requires Windows"))
}
#[cfg(not(windows))]
pub fn phase(_: &str) {}
