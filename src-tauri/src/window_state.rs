use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use tauri::{PhysicalPosition, PhysicalSize, Position, Size, WebviewWindow};

use crate::protocol::{
    clamp_window_bounds, WorkArea, DEFAULT_WINDOW_HEIGHT, DEFAULT_WINDOW_WIDTH, MAX_WINDOW_HEIGHT,
    MAX_WINDOW_WIDTH, MIN_WINDOW_HEIGHT, MIN_WINDOW_WIDTH,
};

const WINDOW_STATE_FILENAME: &str = "window-state.json";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct SavedWindowState {
    pub width: u32,
    pub height: u32,
    #[serde(default)]
    pub x: Option<i32>,
    #[serde(default)]
    pub y: Option<i32>,
    #[serde(default)]
    pub maximized: bool,
}

impl Default for SavedWindowState {
    fn default() -> Self {
        Self {
            width: DEFAULT_WINDOW_WIDTH,
            height: DEFAULT_WINDOW_HEIGHT,
            x: None,
            y: None,
            maximized: false,
        }
    }
}

pub fn window_state_path(data_dir: &Path) -> PathBuf {
    data_dir.join(WINDOW_STATE_FILENAME)
}

pub fn load_window_state(data_dir: &Path) -> Option<SavedWindowState> {
    let path = window_state_path(data_dir);
    let raw = fs::read_to_string(path).ok()?;
    let mut parsed: SavedWindowState = serde_json::from_str(&raw).ok()?;
    parsed.width = parsed.width.clamp(MIN_WINDOW_WIDTH, MAX_WINDOW_WIDTH);
    parsed.height = parsed.height.clamp(MIN_WINDOW_HEIGHT, MAX_WINDOW_HEIGHT);
    Some(parsed)
}

pub fn save_window_state(data_dir: &Path, state: &SavedWindowState) -> Result<(), String> {
    fs::create_dir_all(data_dir)
        .map_err(|err| format!("Failed to create data dir for window state: {err}"))?;
    let path = window_state_path(data_dir);
    let tmp_path = data_dir.join(format!("{WINDOW_STATE_FILENAME}.tmp"));
    let json = serde_json::to_string_pretty(state)
        .map_err(|err| format!("Failed to serialize window state: {err}"))?;
    fs::write(&tmp_path, json)
        .map_err(|err| format!("Failed to write temp window state: {err}"))?;
    if let Err(err) = fs::rename(&tmp_path, &path) {
        // Fallback on Windows if destination exists and rename fails transiently.
        let _ = fs::remove_file(&path);
        fs::rename(&tmp_path, &path)
            .map_err(|err2| format!("Failed to replace window state ({err}; {err2})"))?;
    }
    Ok(())
}

/// Capture the current main window bounds, preserving the previous normal size/position
/// whenever the window is currently maximized, and returning `None` when minimized/fullscreen.
pub fn capture_window_state(
    window: &WebviewWindow,
    previous: Option<&SavedWindowState>,
) -> Option<SavedWindowState> {
    if window.is_minimized().unwrap_or(false) || window.is_fullscreen().unwrap_or(false) {
        return None;
    }

    let is_maximized = window.is_maximized().unwrap_or(false);
    if is_maximized {
        let mut base = previous.cloned().unwrap_or_default();
        base.maximized = true;
        return Some(base);
    }

    let size = window.inner_size().ok()?;
    if size.width < 200 || size.height < 200 {
        return None;
    }
    let scale = window.scale_factor().unwrap_or(1.0);
    let scale = if scale.is_finite() && scale > 0.0 {
        scale
    } else {
        1.0
    };
    let logical_w = ((size.width as f64) / scale).round() as u32;
    let logical_h = ((size.height as f64) / scale).round() as u32;
    let width = logical_w.clamp(MIN_WINDOW_WIDTH, MAX_WINDOW_WIDTH);
    let height = logical_h.clamp(MIN_WINDOW_HEIGHT, MAX_WINDOW_HEIGHT);

    let (x, y) = match window.outer_position() {
        Ok(pos) => (Some(pos.x), Some(pos.y)),
        Err(_) => (None, None),
    };

    Some(SavedWindowState {
        width,
        height,
        x,
        y,
        maximized: false,
    })
}

/// Restore saved bounds onto `window`, clamped to the matching (or primary) monitor's work area.
pub fn apply_window_state(
    window: &WebviewWindow,
    saved: &SavedWindowState,
) {
    let target_monitor = select_monitor(window, saved.x, saved.y);

    if let Some(monitor) = target_monitor {
        let wa = monitor.work_area();
        let work_area = WorkArea {
            x: wa.position.x,
            y: wa.position.y,
            width: wa.size.width,
            height: wa.size.height,
        };
        let scale = monitor.scale_factor();
        let pos = match (saved.x, saved.y) {
            (Some(x), Some(y)) => Some((x, y)),
            _ => None,
        };
        let clamped = clamp_window_bounds(saved.width, saved.height, pos, work_area, scale);

        let _ = window.set_size(Size::Physical(PhysicalSize::new(
            clamped.width,
            clamped.height,
        )));
        if let (Some(x), Some(y)) = (clamped.x, clamped.y) {
            let _ = window.set_position(Position::Physical(PhysicalPosition::new(x, y)));
        } else {
            let _ = window.center();
        }
    } else {
        let w = saved.width.clamp(MIN_WINDOW_WIDTH, MAX_WINDOW_WIDTH);
        let h = saved.height.clamp(MIN_WINDOW_HEIGHT, MAX_WINDOW_HEIGHT);
        let _ = window.set_size(Size::Logical(tauri::LogicalSize::new(w as f64, h as f64)));
        let _ = window.center();
    }

    if saved.maximized {
        let _ = window.maximize();
    }
}

fn select_monitor(
    window: &WebviewWindow,
    saved_x: Option<i32>,
    saved_y: Option<i32>,
) -> Option<tauri::Monitor> {
    if let (Some(x), Some(y)) = (saved_x, saved_y) {
        if let Ok(monitors) = window.available_monitors() {
            // Match a monitor whose work area contains a point slightly inside the saved top-left.
            let probe_x = x.saturating_add(40);
            let probe_y = y.saturating_add(40);
            for mon in &monitors {
                let wa = mon.work_area();
                let right = wa.position.x.saturating_add(wa.size.width as i32);
                let bottom = wa.position.y.saturating_add(wa.size.height as i32);
                if probe_x >= wa.position.x
                    && probe_x < right
                    && probe_y >= wa.position.y
                    && probe_y < bottom
                {
                    return Some(mon.clone());
                }
            }
        }
    }
    window
        .primary_monitor()
        .ok()
        .flatten()
        .or_else(|| window.current_monitor().ok().flatten())
}
