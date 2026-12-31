use std::collections::VecDeque;
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde::Serialize;

use crate::http_local;
use crate::job_object::JobObject;
use crate::protocol::{
    generate_auth_token, parse_sidecar_line, FatalPayload, ReadyPayload, SidecarControlMessage,
    DEFAULT_WINDOW_HEIGHT, DEFAULT_WINDOW_WIDTH,
};

#[cfg(windows)]
use std::os::windows::io::AsRawHandle;
#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const STARTUP_TIMEOUT: Duration = Duration::from_secs(20);
const SHUTDOWN_HTTP_TIMEOUT: Duration = Duration::from_millis(1500);
const SHUTDOWN_WAIT_TIMEOUT: Duration = Duration::from_secs(3);
const SETTINGS_HTTP_TIMEOUT: Duration = Duration::from_millis(1500);
const MAX_STDERR_TAIL_LINES: usize = 15;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BackendConfigDto {
    pub base_url: String,
    pub token: String,
    pub app_version: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct DesktopErrorDto {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone)]
pub struct BackendSettingsSnapshot {
    pub close_to_tray: bool,
    pub remember_window_size: bool,
    pub window_width: u32,
    pub window_height: u32,
}

impl Default for BackendSettingsSnapshot {
    fn default() -> Self {
        Self {
            close_to_tray: true,
            remember_window_size: true,
            window_width: DEFAULT_WINDOW_WIDTH,
            window_height: DEFAULT_WINDOW_HEIGHT,
        }
    }
}

#[derive(Debug, Clone)]
pub enum StartupOutcome {
    Starting,
    Ready {
        port: u16,
        token: String,
        app_version: String,
    },
    Fatal(DesktopErrorDto),
}

struct RunningProcess {
    child: Child,
    port: u16,
    token: String,
    _job: Option<JobObject>,
}

struct SidecarLaunchSpec {
    program: PathBuf,
    args: Vec<String>,
    working_dir: PathBuf,
    app_dir: PathBuf,
    app_exe: Option<PathBuf>,
}

pub struct SidecarManager {
    data_dir: PathBuf,
    resource_dir: Option<PathBuf>,
    outcome_state: Mutex<StartupOutcome>,
    outcome_cv: Condvar,
    process: Mutex<Option<RunningProcess>>,
    lifecycle_lock: Mutex<()>,
}

impl SidecarManager {
    pub fn new(data_dir: PathBuf, resource_dir: Option<PathBuf>) -> Self {
        Self {
            data_dir,
            resource_dir,
            outcome_state: Mutex::new(StartupOutcome::Starting),
            outcome_cv: Condvar::new(),
            process: Mutex::new(None),
            lifecycle_lock: Mutex::new(()),
        }
    }

    pub fn data_dir(&self) -> &Path {
        &self.data_dir
    }

    /// Wait until initial startup (or an active restart) finishes and return the config or error.
    pub fn wait_for_backend_config(&self) -> Result<BackendConfigDto, DesktopErrorDto> {
        let mut guard = self.outcome_state.lock().unwrap_or_else(|e| e.into_inner());
        while matches!(*guard, StartupOutcome::Starting) {
            guard = self.outcome_cv.wait(guard).unwrap_or_else(|e| e.into_inner());
        }
        match &*guard {
            StartupOutcome::Ready {
                port,
                token,
                app_version,
                ..
            } => Ok(BackendConfigDto {
                base_url: format!("http://127.0.0.1:{port}"),
                token: token.clone(),
                app_version: app_version.clone(),
            }),
            StartupOutcome::Fatal(err) => Err(err.clone()),
            StartupOutcome::Starting => unreachable!(),
        }
    }

    /// Return the current `(port, token)` immediately if the sidecar is ready.
    pub fn current_endpoint(&self) -> Option<(u16, String)> {
        let guard = self.outcome_state.lock().unwrap_or_else(|e| e.into_inner());
        match &*guard {
            StartupOutcome::Ready { port, token, .. } => Some((*port, token.clone())),
            _ => None,
        }
    }

    fn set_outcome(&self, next: StartupOutcome) {
        let mut guard = self.outcome_state.lock().unwrap_or_else(|e| e.into_inner());
        *guard = next;
        self.outcome_cv.notify_all();
    }

    /// Spawn the backend sidecar and wait for `MYTUBE_READY` or `MYTUBE_FATAL`.
    pub fn start_blocking(&self) -> StartupOutcome {
        let _lifecycle = self.lifecycle_lock.lock().unwrap_or_else(|e| e.into_inner());
        self.start_locked()
    }

    /// Gracefully shut down the current sidecar (if running) and spawn a fresh instance.
    pub fn restart_blocking(&self) -> StartupOutcome {
        let _lifecycle = self.lifecycle_lock.lock().unwrap_or_else(|e| e.into_inner());
        self.set_outcome(StartupOutcome::Starting);
        self.shutdown_locked();
        self.start_locked()
    }

    /// Gracefully shut down the running sidecar (`POST /api/shutdown`, wait up to 3s, kill fallback).
    pub fn shutdown_gracefully(&self) {
        let _lifecycle = self.lifecycle_lock.lock().unwrap_or_else(|e| e.into_inner());
        self.shutdown_locked();
    }

    fn start_locked(&self) -> StartupOutcome {
        if let Err(err) = fs::create_dir_all(&self.data_dir) {
            let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                code: "data_dir_error".to_string(),
                message: format!(
                    "Could not create MyTube data directory at {}: {err}",
                    self.data_dir.display()
                ),
            });
            self.set_outcome(outcome.clone());
            return outcome;
        }

        let token = match generate_auth_token() {
            Ok(t) => t,
            Err(msg) => {
                let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                    code: "startup_error".to_string(),
                    message: msg,
                });
                self.set_outcome(outcome.clone());
                return outcome;
            }
        };

        let spec = match resolve_launch_spec(self.resource_dir.as_deref()) {
            Ok(s) => s,
            Err(msg) => {
                let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                    code: "sidecar_missing".to_string(),
                    message: msg,
                });
                self.set_outcome(outcome.clone());
                return outcome;
            }
        };

        let log_file = open_sidecar_log(&self.data_dir);
        let shared_log = Arc::new(Mutex::new(log_file));
        write_log_line(
            &shared_log,
            &format!(
                "[mytube-host] spawning sidecar: {} {:?} (app_dir={}, data_dir={})",
                spec.program.display(),
                spec.args,
                spec.app_dir.display(),
                self.data_dir.display()
            ),
        );

        let mut cmd = Command::new(&spec.program);
        cmd.args(&spec.args)
            .current_dir(&spec.working_dir)
            .env("MYTUBE_AUTH_TOKEN", &token)
            .env("MYTUBE_DATA_DIR", &self.data_dir)
            .env("MYTUBE_APP_DIR", &spec.app_dir)
            .env("PYTHONUNBUFFERED", "1")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        if let Some(ref app_exe) = spec.app_exe {
            cmd.env("MYTUBE_APP_EXE", app_exe);
        } else {
            cmd.env_remove("MYTUBE_APP_EXE");
        }

        #[cfg(windows)]
        {
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(err) => {
                let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                    code: "sidecar_spawn_failed".to_string(),
                    message: format!(
                        "Failed to start MyTube backend ({}): {err}",
                        spec.program.display()
                    ),
                });
                self.set_outcome(outcome.clone());
                return outcome;
            }
        };

        let job = attach_child_to_job(&child, &shared_log);

        let stdout = child.stdout.take();
        let stderr = child.stderr.take();

        let stderr_tail = Arc::new(Mutex::new(VecDeque::<String>::with_capacity(
            MAX_STDERR_TAIL_LINES,
        )));

        if let Some(err_pipe) = stderr {
            let log_clone = Arc::clone(&shared_log);
            let tail_clone = Arc::clone(&stderr_tail);
            thread::Builder::new()
                .name("mytube-sidecar-stderr".to_string())
                .spawn(move || {
                    let reader = BufReader::new(err_pipe);
                    for line_res in reader.lines() {
                        match line_res {
                            Ok(line) => {
                                write_log_line(&log_clone, &format!("[stderr] {line}"));
                                let mut tail = tail_clone.lock().unwrap_or_else(|e| e.into_inner());
                                if tail.len() >= MAX_STDERR_TAIL_LINES {
                                    tail.pop_front();
                                }
                                tail.push_back(line);
                            }
                            Err(_) => break,
                        }
                    }
                })
                .ok();
        }

        let (tx, rx) = mpsc::channel::<Result<SidecarControlMessage, ()>>();
        if let Some(out_pipe) = stdout {
            let log_clone = Arc::clone(&shared_log);
            thread::Builder::new()
                .name("mytube-sidecar-stdout".to_string())
                .spawn(move || {
                    let reader = BufReader::new(out_pipe);
                    let mut signaled = false;
                    for line_res in reader.lines() {
                        match line_res {
                            Ok(line) => {
                                write_log_line(&log_clone, &format!("[stdout] {line}"));
                                if !signaled {
                                    if let Some(msg) = parse_sidecar_line(&line) {
                                        signaled = true;
                                        let _ = tx.send(Ok(msg));
                                    }
                                }
                            }
                            Err(_) => break,
                        }
                    }
                    if !signaled {
                        let _ = tx.send(Err(()));
                    }
                })
                .ok();
        } else {
            let _ = tx.send(Err(()));
        }

        match rx.recv_timeout(STARTUP_TIMEOUT) {
            Ok(Ok(SidecarControlMessage::Ready(ReadyPayload { port, pid, version }))) => {
                write_log_line(
                    &shared_log,
                    &format!("[mytube-host] sidecar ready on 127.0.0.1:{port} (pid={pid}, v{version})"),
                );
                {
                    let mut proc_guard = self.process.lock().unwrap_or_else(|e| e.into_inner());
                    *proc_guard = Some(RunningProcess {
                        child,
                        port,
                        token: token.clone(),
                        _job: job,
                    });
                }
                let outcome = StartupOutcome::Ready {
                    port,
                    token,
                    app_version: version,
                };
                self.set_outcome(outcome.clone());
                outcome
            }
            Ok(Ok(SidecarControlMessage::Fatal(FatalPayload { code, message }))) => {
                write_log_line(
                    &shared_log,
                    &format!("[mytube-host] sidecar fatal ({code}): {message}"),
                );
                let _ = wait_or_kill(&mut child, Duration::from_millis(500));
                drop(job);
                let outcome = StartupOutcome::Fatal(DesktopErrorDto { code, message });
                self.set_outcome(outcome.clone());
                outcome
            }
            Ok(Err(())) => {
                let exit_status = wait_or_kill(&mut child, Duration::from_millis(500));
                drop(job);
                let tail_summary = format_stderr_tail(&stderr_tail);
                let code_desc = exit_status
                    .and_then(|s| s.code())
                    .map(|c| format!("exit code {c}"))
                    .unwrap_or_else(|| "unexpected exit".to_string());
                let mut message = format!(
                    "The MyTube backend stopped before becoming ready ({code_desc})."
                );
                if !tail_summary.is_empty() {
                    message.push_str("\n\nDetails:\n");
                    message.push_str(&tail_summary);
                }
                let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                    code: "sidecar_exited".to_string(),
                    message,
                });
                self.set_outcome(outcome.clone());
                outcome
            }
            Err(_) => {
                write_log_line(&shared_log, "[mytube-host] sidecar startup timed out");
                let _ = child.kill();
                let _ = child.wait();
                drop(job);
                let outcome = StartupOutcome::Fatal(DesktopErrorDto {
                    code: "startup_timeout".to_string(),
                    message: format!(
                        "Timed out after {}s waiting for the MyTube backend to start. Check logs in {}.",
                        STARTUP_TIMEOUT.as_secs(),
                        self.data_dir.join("logs").display()
                    ),
                });
                self.set_outcome(outcome.clone());
                outcome
            }
        }
    }

    fn shutdown_locked(&self) {
        let running = {
            let mut proc_guard = self.process.lock().unwrap_or_else(|e| e.into_inner());
            proc_guard.take()
        };
        let Some(mut running) = running else {
            return;
        };

        // Only send HTTP shutdown if the process is still alive.
        let already_exited = matches!(running.child.try_wait(), Ok(Some(_)));
        if !already_exited {
            let _ = http_local::post_json(
                running.port,
                "/api/shutdown",
                &running.token,
                &serde_json::json!({}),
                SHUTDOWN_HTTP_TIMEOUT,
            );
            let _ = wait_or_kill(&mut running.child, SHUTDOWN_WAIT_TIMEOUT);
        }
        // Drop JobObject after child has exited cleanly so SQLite WAL is never interrupted.
        drop(running._job);
    }

    /// Fetch relevant app settings from the running sidecar over loopback HTTP.
    pub fn fetch_settings_snapshot(&self) -> Option<BackendSettingsSnapshot> {
        let (port, token) = self.current_endpoint()?;
        let json = http_local::get_json(port, "/api/settings", &token, SETTINGS_HTTP_TIMEOUT).ok()?;
        let settings = json.get("settings")?;
        let defaults = BackendSettingsSnapshot::default();
        Some(BackendSettingsSnapshot {
            close_to_tray: settings
                .get("app.close_to_tray")
                .and_then(|v| v.as_bool())
                .unwrap_or(defaults.close_to_tray),
            remember_window_size: settings
                .get("app.remember_window_size")
                .and_then(|v| v.as_bool())
                .unwrap_or(defaults.remember_window_size),
            window_width: settings
                .get("app.window_width")
                .and_then(|v| v.as_u64())
                .map(|v| v as u32)
                .unwrap_or(defaults.window_width),
            window_height: settings
                .get("app.window_height")
                .and_then(|v| v.as_u64())
                .map(|v| v as u32)
                .unwrap_or(defaults.window_height),
        })
    }

    /// Best-effort sync of logical window dimensions into SQLite `app.window_width` / `app.window_height`.
    pub fn sync_window_size_to_backend(&self, width: u32, height: u32) {
        let Some((port, token)) = self.current_endpoint() else {
            return;
        };
        let _ = http_local::post_json(
            port,
            "/api/settings/window",
            &token,
            &serde_json::json!({ "width": width, "height": height }),
            SETTINGS_HTTP_TIMEOUT,
        );
    }
}

fn wait_or_kill(child: &mut Child, timeout: Duration) -> Option<std::process::ExitStatus> {
    let deadline = Instant::now() + timeout;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Some(status),
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    return child.wait().ok();
                }
                thread::sleep(Duration::from_millis(25));
            }
            Err(_) => {
                let _ = child.kill();
                return child.wait().ok();
            }
        }
    }
}

#[cfg(windows)]
fn attach_child_to_job(child: &Child, log: &Arc<Mutex<Option<fs::File>>>) -> Option<JobObject> {
    match JobObject::new_kill_on_close_with_breakaway() {
        Ok(job) => {
            if let Err(err) = job.assign_process(child.as_raw_handle()) {
                write_log_line(
                    log,
                    &format!("[mytube-host] warning: failed to assign sidecar to Job Object: {err}"),
                );
                None
            } else {
                Some(job)
            }
        }
        Err(err) => {
            write_log_line(
                log,
                &format!("[mytube-host] warning: failed to create Job Object: {err}"),
            );
            None
        }
    }
}

#[cfg(not(windows))]
fn attach_child_to_job(_child: &Child, _log: &Arc<Mutex<Option<fs::File>>>) -> Option<JobObject> {
    JobObject::new_kill_on_close_with_breakaway().ok()
}

fn resolve_launch_spec(resource_dir: Option<&Path>) -> Result<SidecarLaunchSpec, String> {
    let current_exe = std::env::current_exe().ok();
    let exe_dir = current_exe
        .as_ref()
        .and_then(|p| p.parent())
        .map(Path::to_path_buf);

    if cfg!(debug_assertions) {
        let repo_root = find_dev_repo_root()?;
        if std::env::var("MYTUBE_USE_FROZEN_SIDECAR")
            .map(|v| v == "1" || v.eq_ignore_ascii_case("true"))
            .unwrap_or(false)
        {
            let frozen = repo_root
                .join("build")
                .join("sidecar")
                .join("mytube-backend")
                .join("mytube-backend.exe");
            if frozen.is_file() {
                let working_dir = frozen.parent().unwrap_or(&repo_root).to_path_buf();
                return Ok(SidecarLaunchSpec {
                    program: frozen,
                    args: vec![
                        "--host".to_string(),
                        "127.0.0.1".to_string(),
                        "--port".to_string(),
                        "0".to_string(),
                    ],
                    working_dir,
                    app_dir: repo_root,
                    app_exe: None,
                });
            }
        }

        let python_exe = repo_root.join(".venv").join("Scripts").join("python.exe");
        if !python_exe.is_file() {
            return Err(format!(
                "Development Python virtualenv not found at {}. Run setup or create .venv first.",
                python_exe.display()
            ));
        }

        return Ok(SidecarLaunchSpec {
            program: python_exe,
            args: vec![
                "-m".to_string(),
                "backend.server".to_string(),
                "--host".to_string(),
                "127.0.0.1".to_string(),
                "--port".to_string(),
                "0".to_string(),
            ],
            working_dir: repo_root.clone(),
            app_dir: repo_root,
            app_exe: None,
        });
    }

    // Release mode: locate bundled frozen PyInstaller sidecar.
    let mut candidates: Vec<(PathBuf, PathBuf)> = Vec::new();
    if let Some(res) = resource_dir {
        candidates.push((
            res.join("resources")
                .join("backend")
                .join("mytube-backend")
                .join("mytube-backend.exe"),
            res.join("resources"),
        ));
        candidates.push((
            res.join("backend")
                .join("mytube-backend")
                .join("mytube-backend.exe"),
            res.to_path_buf(),
        ));
    }
    if let Some(ref dir) = exe_dir {
        candidates.push((
            dir.join("resources")
                .join("backend")
                .join("mytube-backend")
                .join("mytube-backend.exe"),
            dir.join("resources"),
        ));
        candidates.push((
            dir.join("backend")
                .join("mytube-backend")
                .join("mytube-backend.exe"),
            dir.clone(),
        ));
    }

    for (sidecar_exe, base_dir) in &candidates {
        if sidecar_exe.is_file() {
            let app_dir = resolve_release_app_dir(base_dir, resource_dir, exe_dir.as_deref());
            let working_dir = sidecar_exe.parent().unwrap_or(base_dir).to_path_buf();
            return Ok(SidecarLaunchSpec {
                program: sidecar_exe.clone(),
                args: vec![
                    "--host".to_string(),
                    "127.0.0.1".to_string(),
                    "--port".to_string(),
                    "0".to_string(),
                ],
                working_dir,
                app_dir,
                app_exe: current_exe,
            });
        }
    }

    let searched = candidates
        .iter()
        .map(|(p, _)| p.display().to_string())
        .collect::<Vec<_>>()
        .join(", ");
    Err(format!(
        "Bundled MyTube backend executable (mytube-backend.exe) was not found. Checked: {searched}"
    ))
}

fn resolve_release_app_dir(
    matched_base: &Path,
    resource_dir: Option<&Path>,
    exe_dir: Option<&Path>,
) -> PathBuf {
    let mut dirs_to_check: Vec<PathBuf> = vec![matched_base.to_path_buf()];
    if let Some(res) = resource_dir {
        dirs_to_check.push(res.join("resources"));
        dirs_to_check.push(res.to_path_buf());
    }
    if let Some(exe) = exe_dir {
        dirs_to_check.push(exe.join("resources"));
        dirs_to_check.push(exe.to_path_buf());
    }
    for dir in &dirs_to_check {
        if dir.join("bin").is_dir() {
            return dir.clone();
        }
    }
    matched_base.to_path_buf()
}

fn find_dev_repo_root() -> Result<PathBuf, String> {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(parent) = manifest_dir.parent() {
        if parent.join("backend").join("server.py").is_file() {
            return Ok(parent.to_path_buf());
        }
    }

    if let Ok(cwd) = std::env::current_dir() {
        for ancestor in cwd.ancestors() {
            if ancestor.join("backend").join("server.py").is_file() {
                return Ok(ancestor.to_path_buf());
            }
        }
    }

    if let Ok(exe) = std::env::current_exe() {
        for ancestor in exe.ancestors() {
            if ancestor.join("backend").join("server.py").is_file() {
                return Ok(ancestor.to_path_buf());
            }
        }
    }

    Err("Could not locate MyTube repository root containing backend/server.py.".to_string())
}

fn open_sidecar_log(data_dir: &Path) -> Option<fs::File> {
    let logs_dir = data_dir.join("logs");
    let _ = fs::create_dir_all(&logs_dir);
    let log_path = logs_dir.join("mytube-sidecar.log");
    OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_path)
        .ok()
}

fn write_log_line(log: &Arc<Mutex<Option<fs::File>>>, line: &str) {
    let mut guard = log.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(file) = guard.as_mut() {
        let _ = writeln!(file, "{line}");
    }
}

fn format_stderr_tail(tail: &Arc<Mutex<VecDeque<String>>>) -> String {
    let guard = tail.lock().unwrap_or_else(|e| e.into_inner());
    guard.iter().cloned().collect::<Vec<_>>().join("\n")
}
