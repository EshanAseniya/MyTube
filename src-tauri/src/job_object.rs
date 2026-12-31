//! Windows Job Object wrapper ensuring the managed backend sidecar is terminated
//! automatically if the host process crashes or is forcefully terminated, while
//! allowing detached `mpv.exe` player windows to break away cleanly.

#[cfg(windows)]
mod imp {
    use std::ffi::c_void;
    use std::io;
    use std::mem::{size_of, zeroed};
    use std::os::windows::io::RawHandle;
    use std::ptr::null_mut;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_BREAKAWAY_OK, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct JobObject {
        handle: HANDLE,
    }

    // Win32 kernel Job Object handles are safe to send and share across threads.
    unsafe impl Send for JobObject {}
    unsafe impl Sync for JobObject {}

    impl JobObject {
        /// Create a Windows Job Object configured with:
        /// - `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`: prevents orphan sidecar processes.
        /// - `JOB_OBJECT_LIMIT_BREAKAWAY_OK`: allows detached `mpv.exe` children to break away.
        pub fn new_kill_on_close_with_breakaway() -> io::Result<Self> {
            let handle = unsafe { CreateJobObjectW(null_mut(), null_mut()) };
            if handle.is_null() {
                return Err(io::Error::last_os_error());
            }

            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { zeroed() };
            info.BasicLimitInformation.LimitFlags =
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;

            let ok = unsafe {
                SetInformationJobObject(
                    handle,
                    JobObjectExtendedLimitInformation,
                    (&info as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION) as *const c_void,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                )
            };
            if ok == 0 {
                let err = io::Error::last_os_error();
                unsafe {
                    CloseHandle(handle);
                }
                return Err(err);
            }

            Ok(Self { handle })
        }

        pub fn assign_process(&self, process_handle: RawHandle) -> io::Result<()> {
            let ok = unsafe { AssignProcessToJobObject(self.handle, process_handle as HANDLE) };
            if ok == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = null_mut();
            }
        }
    }
}

#[cfg(not(windows))]
mod imp {
    use std::io;

    pub struct JobObject;

    impl JobObject {
        pub fn new_kill_on_close_with_breakaway() -> io::Result<Self> {
            Ok(Self)
        }
    }
}

pub use imp::JobObject;

#[cfg(all(test, windows))]
mod tests {
    use super::JobObject;

    #[test]
    fn creates_windows_job_object_successfully() {
        let job = JobObject::new_kill_on_close_with_breakaway();
        assert!(job.is_ok(), "JobObject creation failed: {:?}", job.err());
    }
}
