//! Minimal, proxy-immune loopback HTTP/1.1 client strictly for `127.0.0.1:<port>`.
//! Avoids Windows/environment HTTP proxy interception and heavy external HTTP crates.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::Duration;

#[derive(Debug, Clone)]
pub struct LocalHttpResponse {
    pub status: u16,
    pub body: Vec<u8>,
}

pub fn get_json(
    port: u16,
    path: &str,
    token: &str,
    timeout: Duration,
) -> Result<serde_json::Value, String> {
    let resp = send_request("GET", port, path, token, None, timeout)?;
    if !(200..300).contains(&resp.status) {
        return Err(format!("GET {path} returned HTTP {}", resp.status));
    }
    serde_json::from_slice(&resp.body)
        .map_err(|err| format!("Invalid JSON from GET {path}: {err}"))
}

pub fn post_json(
    port: u16,
    path: &str,
    token: &str,
    payload: &serde_json::Value,
    timeout: Duration,
) -> Result<LocalHttpResponse, String> {
    let body = serde_json::to_vec(payload)
        .map_err(|err| format!("Failed to serialize JSON payload for {path}: {err}"))?;
    send_request("POST", port, path, token, Some(&body), timeout)
}

pub fn send_request(
    method: &str,
    port: u16,
    path: &str,
    token: &str,
    body: Option<&[u8]>,
    timeout: Duration,
) -> Result<LocalHttpResponse, String> {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = TcpStream::connect_timeout(&addr, timeout)
        .map_err(|err| format!("Failed to connect to 127.0.0.1:{port}: {err}"))?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let payload = body.unwrap_or(&[]);
    let mut header = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n"
    );
    if !token.is_empty() {
        header.push_str(&format!("X-MyTube-Token: {token}\r\n"));
    }
    if body.is_some() {
        header.push_str("Content-Type: application/json\r\n");
        header.push_str(&format!("Content-Length: {}\r\n", payload.len()));
    }
    header.push_str("\r\n");

    let mut request_bytes = Vec::with_capacity(header.len() + payload.len());
    request_bytes.extend_from_slice(header.as_bytes());
    request_bytes.extend_from_slice(payload);

    stream
        .write_all(&request_bytes)
        .map_err(|err| format!("Failed to write request: {err}"))?;
    let _ = stream.flush();

    let mut raw = Vec::new();
    stream
        .read_to_end(&mut raw)
        .map_err(|err| format!("Failed to read response from 127.0.0.1:{port}: {err}"))?;

    parse_http_response(&raw)
}

fn parse_http_response(raw: &[u8]) -> Result<LocalHttpResponse, String> {
    let sep = raw
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or_else(|| "Malformed HTTP response (missing header separator)".to_string())?;

    let head = std::str::from_utf8(&raw[..sep])
        .map_err(|err| format!("Non-UTF8 HTTP response headers: {err}"))?;
    let body_raw = &raw[sep + 4..];

    let mut lines = head.split("\r\n");
    let status_line = lines
        .next()
        .ok_or_else(|| "Empty HTTP status line".to_string())?;
    let status = status_line
        .split_whitespace()
        .nth(1)
        .and_then(|s| s.parse::<u16>().ok())
        .ok_or_else(|| format!("Invalid HTTP status line: {status_line}"))?;

    let mut is_chunked = false;
    for line in lines {
        if let Some((k, v)) = line.split_once(':') {
            if k.trim().eq_ignore_ascii_case("transfer-encoding")
                && v.to_ascii_lowercase().contains("chunked")
            {
                is_chunked = true;
            }
        }
    }

    let body = if is_chunked {
        decode_chunked(body_raw)?
    } else {
        body_raw.to_vec()
    };

    Ok(LocalHttpResponse { status, body })
}

fn decode_chunked(mut input: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    loop {
        let Some(pos) = input.windows(2).position(|w| w == b"\r\n") else {
            return Err("Malformed chunked response (missing size CRLF)".to_string());
        };
        let size_line = std::str::from_utf8(&input[..pos])
            .map_err(|_| "Invalid UTF-8 in chunk size".to_string())?;
        let size_hex = size_line.split(';').next().unwrap_or("").trim();
        let size = usize::from_str_radix(size_hex, 16)
            .map_err(|_| format!("Invalid chunk size: {size_hex}"))?;
        input = &input[pos + 2..];
        if size == 0 {
            break;
        }
        if input.len() < size + 2 {
            return Err("Truncated chunked response body".to_string());
        }
        out.extend_from_slice(&input[..size]);
        input = &input[size + 2..];
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::thread;

    #[test]
    fn performs_loopback_get_and_post_with_token() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind");
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            for _ in 0..2 {
                let (mut sock, _) = listener.accept().expect("accept");
                let mut req_bytes = Vec::new();
                let mut buf = [0u8; 2048];
                loop {
                    let n = sock.read(&mut buf).expect("read");
                    if n == 0 {
                        break;
                    }
                    req_bytes.extend_from_slice(&buf[..n]);
                    if let Some(sep) = req_bytes.windows(4).position(|w| w == b"\r\n\r\n") {
                        let head = std::str::from_utf8(&req_bytes[..sep]).unwrap_or("");
                        let content_len = head
                            .lines()
                            .find_map(|l| {
                                let (k, v) = l.split_once(':')?;
                                k.trim()
                                    .eq_ignore_ascii_case("content-length")
                                    .then(|| v.trim().parse::<usize>().ok())
                                    .flatten()
                            })
                            .unwrap_or(0);
                        if req_bytes.len() >= sep + 4 + content_len {
                            break;
                        }
                    }
                }
                let req = String::from_utf8_lossy(&req_bytes);
                assert!(req.contains("X-MyTube-Token: secret123"));
                if req.starts_with("GET /api/settings") {
                    let body = r#"{"settings":{"app.close_to_tray":true}}"#;
                    let resp = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                        body.len(),
                        body
                    );
                    sock.write_all(resp.as_bytes()).unwrap();
                } else if req.starts_with("POST /api/shutdown") {
                    assert!(req.ends_with("{}"));
                    let body = r#"{"status":"shutting_down"}"#;
                    let chunk = format!("{:x}\r\n{}\r\n0\r\n\r\n", body.len(), body);
                    let resp = format!(
                        "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n{}",
                        chunk
                    );
                    sock.write_all(resp.as_bytes()).unwrap();
                }
                let _ = sock.flush();
                let _ = sock.shutdown(std::net::Shutdown::Write);
            }
        });

        let val = get_json(port, "/api/settings", "secret123", Duration::from_secs(2))
            .expect("GET json");
        assert_eq!(val["settings"]["app.close_to_tray"], true);

        let post = post_json(
            port,
            "/api/shutdown",
            "secret123",
            &serde_json::json!({}),
            Duration::from_secs(2),
        )
        .expect("POST json");
        assert_eq!(post.status, 200);
        let parsed: serde_json::Value = serde_json::from_slice(&post.body).unwrap();
        assert_eq!(parsed["status"], "shutting_down");

        server.join().unwrap();
    }
}
