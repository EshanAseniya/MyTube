mod http_local;
mod job_object;
mod protocol;
mod sidecar;
mod window_state;

use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, State, WindowEvent};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

use crate::protocol::parse_launch_args;
use crate::sidecar::{
    BackendConfigDto, BackendSettingsSnapshot, DesktopErrorDto, SidecarManager, StartupOutcome,
};
use crate::window_state::{
    apply_window_state, capture_window_state, load_window_state, save_window_state,
    SavedWindowState,
};

const TRAY_ID: &str = "mytube-tray";
const MENU_OPEN_ID: &str = "tray-open";
const MENU_QUIT_ID: &str = "tray-quit";
const WINDOW_SAVE_DEBOUNCE: Duration = Duration::from_millis(400);

#[derive(Debug, Clone, Serialize)]
struct PickFolderDto {
    path: Option<String>,
    cancelled: bool,
}

struct AppState {
    sidecar: Arc<SidecarManager>,
    cached_settings: Mutex<BackendSettingsSnapshot>,
    last_window_state: Mutex<Option<SavedWindowState>>,
    bounds_restored: AtomicBool,
    user_requested_show: AtomicBool,
    is_quitting: AtomicBool,
    save_deadline: Mutex<Option<Instant>>,
    save_worker_active: AtomicBool,
}

impl AppState {
    fn new(sidecar: Arc<SidecarManager>) -> Self {
        let initial_saved = load_window_state(sidecar.data_dir());
        Self {
            sidecar,
            cached_settings: Mutex::new(BackendSettingsSnapshot::default()),
            last_window_state: Mutex::new(initial_saved),
            bounds_restored: AtomicBool::new(false),
            user_requested_show: AtomicBool::new(false),
            is_quitting: AtomicBool::new(false),
            save_deadline: Mutex::new(None),
            save_worker_active: AtomicBool::new(false),
        }
    }

    fn update_cached_settings(&self, snapshot: BackendSettingsSnapshot) {
        let mut guard = self
            .cached_settings
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        *guard = snapshot;
    }

    fn get_cached_settings(&self) -> BackendSettingsSnapshot {
        self.cached_settings
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clone()
    }

    /// Refresh settings from the backend if available, falling back to cached values.
    fn resolve_latest_settings(&self) -> BackendSettingsSnapshot {
        if let Some(fresh) = self.sidecar.fetch_settings_snapshot() {
            self.update_cached_settings(fresh.clone());
            fresh
        } else {
            self.get_cached_settings()
        }
    }

    /// Capture and persist window bounds if `app.remember_window_size` is enabled.
    fn persist_window_bounds(&self, app: &AppHandle, refresh_setting: bool) {
        if !self.bounds_restored.load(Ordering::SeqCst) {
            return;
        }
        let remember = if refresh_setting {
            self.resolve_latest_settings().remember_window_size
        } else {
            self.get_cached_settings().remember_window_size
        };
        if !remember {
            return;
        }
        let Some(window) = app.get_webview_window("main") else {
            return;
        };
        let previous = self
            .last_window_state
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        let Some(captured) = capture_window_state(&window, previous.as_ref()) else {
            return;
        };
        if previous.as_ref() == Some(&captured) {
            return;
        }
        {
            let mut guard = self
                .last_window_state
                .lock()
                .unwrap_or_else(|e| e.into_inner());
            *guard = Some(captured.clone());
        }
        let _ = save_window_state(self.sidecar.data_dir(), &captured);
        self.sidecar
            .sync_window_size_to_backend(captured.width, captured.height);
    }
}

fn show_and_focus_main_window(app: &AppHandle) {
    if let Some(state) = app.try_state::<Arc<AppState>>() {
        state.user_requested_show.store(true, Ordering::SeqCst);
    }
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn restore_initial_window_bounds(app: &AppHandle, state: &Arc<AppState>, snapshot: &BackendSettingsSnapshot) {
    if state.bounds_restored.swap(true, Ordering::SeqCst) {
        return;
    }
    if !snapshot.remember_window_size {
        return;
    }
    let Some(window) = app.get_webview_window("main") else {
        return;
    };

    let target = load_window_state(state.sidecar.data_dir()).unwrap_or(SavedWindowState {
        width: snapshot.window_width,
        height: snapshot.window_height,
        x: None,
        y: None,
        maximized: false,
    });
    {
        let mut guard = state
            .last_window_state
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        *guard = Some(target.clone());
    }
    apply_window_state(&window, &target);
}

fn trigger_graceful_quit(app: AppHandle) {
    let Some(state) = app.try_state::<Arc<AppState>>() else {
        app.exit(0);
        return;
    };
    let state = Arc::clone(state.inner());
    if state.is_quitting.swap(true, Ordering::SeqCst) {
        return;
    }

    // Hide the window immediately so closing feels instant while sidecar flushes SQLite WAL.
    if let Some(window) = app.get_webview_window("main") {
        state.persist_window_bounds(&app, true);
        let _ = window.hide();
    }

    tauri::async_runtime::spawn_blocking(move || {
        state.sidecar.shutdown_gracefully();
        app.exit(0);
    });
}

fn setup_system_tray(app: &tauri::App) -> tauri::Result<()> {
    let open_item = MenuItem::with_id(app, MENU_OPEN_ID, "Open MyTube", true, None::<&str>)?;
    let quit_item = MenuItem::with_id(app, MENU_QUIT_ID, "Quit MyTube", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open_item, &quit_item])?;

    let mut builder = TrayIconBuilder::with_id(TRAY_ID)
        .tooltip("MyTube")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            MENU_OPEN_ID => show_and_focus_main_window(app),
            MENU_QUIT_ID => trigger_graceful_quit(app.clone()),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_and_focus_main_window(tray.app_handle());
            }
        });

    if let Some(icon) = app.default_window_icon().cloned() {
        builder = builder.icon(icon);
    }

    builder.build(app)?;
    Ok(())
}

#[tauri::command]
async fn get_backend_config(
    state: State<'_, Arc<AppState>>,
) -> Result<BackendConfigDto, DesktopErrorDto> {
    let sidecar = Arc::clone(&state.sidecar);
    tauri::async_runtime::spawn_blocking(move || sidecar.wait_for_backend_config())
        .await
        .map_err(|err| DesktopErrorDto {
            code: "startup_error".to_string(),
            message: format!("Failed while waiting for backend startup: {err}"),
        })?
}

#[tauri::command]
async fn pick_folder(
    app: AppHandle,
    initial_dir: Option<String>,
) -> Result<PickFolderDto, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut dialog = app.dialog().file().set_title("Select Video Folder");
        if let Some(raw_dir) = initial_dir {
            let trimmed = raw_dir.trim();
            if !trimmed.is_empty() {
                let candidate = PathBuf::from(trimmed);
                if candidate.is_dir() {
                    dialog = dialog.set_directory(candidate);
                }
            }
        }
        match dialog.blocking_pick_folder() {
            Some(file_path) => match file_path.into_path() {
                Ok(path) => Ok(PickFolderDto {
                    path: Some(path.to_string_lossy().into_owned()),
                    cancelled: false,
                }),
                Err(err) => Err(format!("Selected folder path is invalid: {err}")),
            },
            None => Ok(PickFolderDto {
                path: None,
                cancelled: true,
            }),
        }
    })
    .await
    .map_err(|err| format!("Folder picker task failed: {err}"))?
}

#[tauri::command]
async fn open_data_folder(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    let data_dir = state.sidecar.data_dir().to_path_buf();
    fs::create_dir_all(&data_dir)
        .map_err(|err| format!("Failed to create data directory {}: {err}", data_dir.display()))?;
    app.opener()
        .open_path(data_dir.to_string_lossy().into_owned(), None::<&str>)
        .map_err(|err| format!("Failed to open data folder: {err}"))
}

#[tauri::command]
async fn quit_app(app: AppHandle) -> Result<(), String> {
    trigger_graceful_quit(app);
    Ok(())
}

#[tauri::command]
async fn restart_app(
    app: AppHandle,
    state: State<'_, Arc<AppState>>,
) -> Result<(), String> {
    let state_arc = Arc::clone(state.inner());
    let app_for_task = app.clone();
    let outcome = tauri::async_runtime::spawn_blocking(move || {
        state_arc.persist_window_bounds(&app_for_task, true);
        let next = state_arc.sidecar.restart_blocking();
        if matches!(next, StartupOutcome::Ready { .. }) {
            if let Some(snapshot) = state_arc.sidecar.fetch_settings_snapshot() {
                state_arc.update_cached_settings(snapshot);
            }
        }
        next
    })
    .await
    .map_err(|err| format!("Restart task failed: {err}"))?;

    match outcome {
        StartupOutcome::Ready { .. } | StartupOutcome::Fatal(_) => {
            if let Some(window) = app.get_webview_window("main") {
                window
                    .reload()
                    .map_err(|err| format!("Failed to reload MyTube window: {err}"))?;
            }
            Ok(())
        }
        StartupOutcome::Starting => Err("Backend restart did not complete.".to_string()),
    }
}

pub fn run() {
    let launch_args = parse_launch_args(std::env::args().skip(1));

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_and_focus_main_window(app);
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .setup(move |app| {
            let data_dir = app.path().app_local_data_dir()?;
            let _ = fs::create_dir_all(&data_dir);
            let resource_dir = app.path().resource_dir().ok();

            let sidecar = Arc::new(SidecarManager::new(data_dir, resource_dir));
            let state = Arc::new(AppState::new(Arc::clone(&sidecar)));
            app.manage(Arc::clone(&state));

            setup_system_tray(app)?;

            let app_handle = app.handle().clone();
            let state_for_boot = Arc::clone(&state);
            let minimized = launch_args.minimized;

            tauri::async_runtime::spawn_blocking(move || {
                let outcome = state_for_boot.sidecar.start_blocking();
                match outcome {
                    StartupOutcome::Ready { .. } => {
                        let snapshot = state_for_boot.resolve_latest_settings();
                        let app_ui = app_handle.clone();
                        let state_ui = Arc::clone(&state_for_boot);
                        let _ = app_handle.run_on_main_thread(move || {
                            restore_initial_window_bounds(&app_ui, &state_ui, &snapshot);
                            if !minimized || state_ui.user_requested_show.load(Ordering::SeqCst) {
                                show_and_focus_main_window(&app_ui);
                            }
                        });
                    }
                    StartupOutcome::Fatal(_) => {
                        state_for_boot.bounds_restored.store(true, Ordering::SeqCst);
                        let app_ui = app_handle.clone();
                        let state_ui = Arc::clone(&state_for_boot);
                        let _ = app_handle.run_on_main_thread(move || {
                            if !minimized || state_ui.user_requested_show.load(Ordering::SeqCst) {
                                show_and_focus_main_window(&app_ui);
                            }
                        });
                    }
                    StartupOutcome::Starting => {}
                }
            });

            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() != "main" {
                return;
            }
            let app = window.app_handle().clone();
            let Some(state) = app.try_state::<Arc<AppState>>() else {
                return;
            };
            let state = Arc::clone(state.inner());

            match event {
                WindowEvent::CloseRequested { api, .. } => {
                    if state.is_quitting.load(Ordering::SeqCst) {
                        return;
                    }
                    api.prevent_close();
                    let app_clone = app.clone();
                    let state_clone = Arc::clone(&state);
                    tauri::async_runtime::spawn_blocking(move || {
                        if state_clone.sidecar.current_endpoint().is_none() {
                            trigger_graceful_quit(app_clone);
                            return;
                        }
                        let snapshot = state_clone.resolve_latest_settings();
                        if snapshot.remember_window_size {
                            state_clone.persist_window_bounds(&app_clone, false);
                        }
                        if snapshot.close_to_tray {
                            if let Some(win) = app_clone.get_webview_window("main") {
                                let _ = win.hide();
                            }
                        } else {
                            trigger_graceful_quit(app_clone);
                        }
                    });
                }
                WindowEvent::Resized(_) | WindowEvent::Moved(_) => {
                    if !state.bounds_restored.load(Ordering::SeqCst)
                        || state.is_quitting.load(Ordering::SeqCst)
                        || !window.is_visible().unwrap_or(false)
                    {
                        return;
                    }
                    {
                        let mut deadline = state
                            .save_deadline
                            .lock()
                            .unwrap_or_else(|e| e.into_inner());
                        *deadline = Some(Instant::now() + WINDOW_SAVE_DEBOUNCE);
                    }
                    if state
                        .save_worker_active
                        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
                        .is_err()
                    {
                        return;
                    }
                    let app_clone = app.clone();
                    let state_clone = Arc::clone(&state);
                    tauri::async_runtime::spawn_blocking(move || {
                        loop {
                            let wait = {
                                let guard = state_clone
                                    .save_deadline
                                    .lock()
                                    .unwrap_or_else(|e| e.into_inner());
                                match *guard {
                                    Some(target) => target.saturating_duration_since(Instant::now()),
                                    None => Duration::ZERO,
                                }
                            };
                            if !wait.is_zero() {
                                std::thread::sleep(wait);
                                continue;
                            }
                            {
                                let mut guard = state_clone
                                    .save_deadline
                                    .lock()
                                    .unwrap_or_else(|e| e.into_inner());
                                if let Some(target) = *guard {
                                    if target > Instant::now() {
                                        continue;
                                    }
                                }
                                *guard = None;
                            }
                            if !state_clone.is_quitting.load(Ordering::SeqCst) {
                                state_clone.persist_window_bounds(&app_clone, true);
                            }
                            state_clone.save_worker_active.store(false, Ordering::SeqCst);
                            // Re-check in case another event arrived right before clearing active flag.
                            let has_more = state_clone
                                .save_deadline
                                .lock()
                                .unwrap_or_else(|e| e.into_inner())
                                .is_some();
                            if has_more
                                && state_clone
                                    .save_worker_active
                                    .compare_exchange(
                                        false,
                                        true,
                                        Ordering::SeqCst,
                                        Ordering::SeqCst,
                                    )
                                    .is_ok()
                            {
                                continue;
                            }
                            break;
                        }
                    });
                }
                _ => {}
            }
        })
        .invoke_handler(tauri::generate_handler![
            get_backend_config,
            pick_folder,
            open_data_folder,
            quit_app,
            restart_app,
        ])
        .build(tauri::generate_context!())
        .expect("error while building MyTube desktop application");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<Arc<AppState>>() {
                state.sidecar.shutdown_gracefully();
            }
        }
    });
}
