use serde::{Deserialize, Serialize};

pub const MIN_WINDOW_WIDTH: u32 = 760;
pub const MIN_WINDOW_HEIGHT: u32 = 480;
pub const MAX_WINDOW_WIDTH: u32 = 7680;
pub const MAX_WINDOW_HEIGHT: u32 = 4320;
pub const DEFAULT_WINDOW_WIDTH: u32 = 1280;
pub const DEFAULT_WINDOW_HEIGHT: u32 = 800;

const READY_PREFIX: &str = "MYTUBE_READY ";
const FATAL_PREFIX: &str = "MYTUBE_FATAL ";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReadyPayload {
    pub port: u16,
    pub pid: u32,
    pub version: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FatalPayload {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SidecarControlMessage {
    Ready(ReadyPayload),
    Fatal(FatalPayload),
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct LaunchArgs {
    pub minimized: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct WorkArea {
    pub x: i32,
    pub y: i32,
    pub width: u32,
    pub height: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ClampedBounds {
    pub x: Option<i32>,
    pub y: Option<i32>,
    pub width: u32,
    pub height: u32,
}

/// Parse a single stdout line emitted by the Python backend sidecar.
/// Recognizes `MYTUBE_READY {...}` and `MYTUBE_FATAL {...}` lines (ignoring leading/trailing whitespace).
pub fn parse_sidecar_line(line: &str) -> Option<SidecarControlMessage> {
    let trimmed = line.trim();
    if let Some(json_str) = trimmed.strip_prefix(READY_PREFIX) {
        let payload: ReadyPayload = serde_json::from_str(json_str.trim()).ok()?;
        if payload.port == 0 {
            return None;
        }
        return Some(SidecarControlMessage::Ready(payload));
    }
    if let Some(json_str) = trimmed.strip_prefix(FATAL_PREFIX) {
        let payload: FatalPayload = serde_json::from_str(json_str.trim()).ok()?;
        if payload.code.trim().is_empty() || payload.message.trim().is_empty() {
            return None;
        }
        return Some(SidecarControlMessage::Fatal(payload));
    }
    None
}

/// Parse CLI flags passed to `MyTube.exe` (excluding argv[0]).
pub fn parse_launch_args<I, S>(args: I) -> LaunchArgs
where
    I: IntoIterator<Item = S>,
    S: AsRef<str>,
{
    let mut parsed = LaunchArgs::default();
    for arg in args {
        let trimmed = arg.as_ref().trim();
        if trimmed.eq_ignore_ascii_case("--minimized") {
            parsed.minimized = true;
        }
    }
    parsed
}

/// Generate a cryptographically random 256-bit (64 hex char) authentication token.
pub fn generate_auth_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes)
        .map_err(|err| format!("Failed to generate random auth token: {err}"))?;
    let mut hex = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write;
        let _ = write!(&mut hex, "{b:02x}");
    }
    Ok(hex)
}

/// Clamp physical window dimensions and optional position to the given monitor work area,
/// enforcing minimum logical size (`760x480` scaled by `scale_factor`).
pub fn clamp_window_bounds(
    logical_width: u32,
    logical_height: u32,
    pos: Option<(i32, i32)>,
    work_area: WorkArea,
    scale_factor: f64,
) -> ClampedBounds {
    let scale = if scale_factor.is_finite() && scale_factor > 0.0 {
        scale_factor
    } else {
        1.0
    };

    let min_w = ((MIN_WINDOW_WIDTH as f64) * scale).round() as u32;
    let min_h = ((MIN_WINDOW_HEIGHT as f64) * scale).round() as u32;
    let max_w = ((MAX_WINDOW_WIDTH as f64) * scale).round() as u32;
    let max_h = ((MAX_WINDOW_HEIGHT as f64) * scale).round() as u32;

    let desired_w = ((logical_width.clamp(MIN_WINDOW_WIDTH, MAX_WINDOW_WIDTH) as f64) * scale)
        .round() as u32;
    let desired_h = ((logical_height.clamp(MIN_WINDOW_HEIGHT, MAX_WINDOW_HEIGHT) as f64) * scale)
        .round() as u32;

    let avail_w = work_area.width.max(1);
    let avail_h = work_area.height.max(1);

    let effective_min_w = min_w.min(avail_w);
    let effective_min_h = min_h.min(avail_h);
    let effective_max_w = max_w.min(avail_w).max(effective_min_w);
    let effective_max_h = max_h.min(avail_h).max(effective_min_h);

    let width = desired_w.clamp(effective_min_w, effective_max_w);
    let height = desired_h.clamp(effective_min_h, effective_max_h);

    let (x, y) = match pos {
        Some((px, py)) => {
            let max_x = work_area
                .x
                .saturating_add(avail_w.saturating_sub(width) as i32);
            let max_y = work_area
                .y
                .saturating_add(avail_h.saturating_sub(height) as i32);
            let clamped_x = px.clamp(work_area.x, max_x.max(work_area.x));
            let clamped_y = py.clamp(work_area.y, max_y.max(work_area.y));
            (Some(clamped_x), Some(clamped_y))
        }
        None => (None, None),
    };

    ClampedBounds {
        x,
        y,
        width,
        height,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_valid_mytube_ready_line() {
        let line = r#"MYTUBE_READY {"port": 54321, "pid": 9876, "version": "0.1.0"}"#;
        let parsed = parse_sidecar_line(line);
        assert_eq!(
            parsed,
            Some(SidecarControlMessage::Ready(ReadyPayload {
                port: 54321,
                pid: 9876,
                version: "0.1.0".to_string(),
            }))
        );
    }

    #[test]
    fn parses_ready_line_with_whitespace_and_crlf() {
        let line = "  MYTUBE_READY {\"port\":8080,\"pid\":123,\"version\":\"0.2.0\"} \r\n";
        let parsed = parse_sidecar_line(line);
        assert_eq!(
            parsed,
            Some(SidecarControlMessage::Ready(ReadyPayload {
                port: 8080,
                pid: 123,
                version: "0.2.0".to_string(),
            }))
        );
    }

    #[test]
    fn rejects_ready_line_with_zero_port_or_bad_json() {
        assert_eq!(
            parse_sidecar_line(r#"MYTUBE_READY {"port": 0, "pid": 1, "version": "0.1.0"}"#),
            None
        );
        assert_eq!(parse_sidecar_line("MYTUBE_READY not-json"), None);
        assert_eq!(parse_sidecar_line("INFO: Uvicorn running on http://127.0.0.1:8765"), None);
    }

    #[test]
    fn parses_valid_mytube_fatal_line() {
        let line = r#"MYTUBE_FATAL {"code": "database_too_new", "message": "Database schema v99 is newer than v8."}"#;
        let parsed = parse_sidecar_line(line);
        assert_eq!(
            parsed,
            Some(SidecarControlMessage::Fatal(FatalPayload {
                code: "database_too_new".to_string(),
                message: "Database schema v99 is newer than v8.".to_string(),
            }))
        );
    }

    #[test]
    fn rejects_incomplete_fatal_line() {
        assert_eq!(
            parse_sidecar_line(r#"MYTUBE_FATAL {"code": "", "message": "oops"}"#),
            None
        );
        assert_eq!(
            parse_sidecar_line(r#"MYTUBE_FATAL {"code": "database_too_new", "message": "  "}"#),
            None
        );
        assert_eq!(parse_sidecar_line("MYTUBE_FATAL {"), None);
    }

    #[test]
    fn parses_cli_minimized_flag() {
        assert!(!parse_launch_args::<[&str; 0], &str>([]).minimized);
        assert!(!parse_launch_args(["--other", "value"]).minimized);
        assert!(parse_launch_args(["--minimized"]).minimized);
        assert!(parse_launch_args(["--foo", "--MINIMIZED", "--bar"]).minimized);
    }

    #[test]
    fn generates_distinct_64_char_hex_tokens() {
        let a = generate_auth_token().expect("token a");
        let b = generate_auth_token().expect("token b");
        assert_eq!(a.len(), 64);
        assert_eq!(b.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(a, b);
    }

    #[test]
    fn clamps_bounds_to_monitor_work_area_and_min_size() {
        let work = WorkArea {
            x: 0,
            y: 0,
            width: 1920,
            height: 1040,
        };
        // Below minimum logical size gets raised to 760x480
        let small = clamp_window_bounds(400, 300, Some((-200, -50)), work, 1.0);
        assert_eq!(small.width, 760);
        assert_eq!(small.height, 480);
        assert_eq!(small.x, Some(0));
        assert_eq!(small.y, Some(0));

        // Oversized window gets clamped to work area and brought on-screen
        let huge = clamp_window_bounds(3000, 2000, Some((2500, 1500)), work, 1.0);
        assert_eq!(huge.width, 1920);
        assert_eq!(huge.height, 1040);
        assert_eq!(huge.x, Some(0));
        assert_eq!(huge.y, Some(0));

        // DPI-scaled normal window inside secondary monitor offset
        let secondary = WorkArea {
            x: 1920,
            y: 0,
            width: 2560,
            height: 1400,
        };
        let scaled = clamp_window_bounds(1280, 800, Some((2000, 100)), secondary, 1.25);
        assert_eq!(scaled.width, 1600);
        assert_eq!(scaled.height, 1000);
        assert_eq!(scaled.x, Some(2000));
        assert_eq!(scaled.y, Some(100));
    }
}
