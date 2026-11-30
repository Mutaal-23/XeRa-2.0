//! XeRa desktop shell.
//!
//! Starts the Python service if it is not already listening, then opens one
//! native window on it. Closing the window stops the service it started.
//!
//! Two layouts are supported: a source checkout (`XERA_HOME`, or this repo's
//! path) and an installed package, where the service ships as a sidecar next
//! to the binary. Installed builds keep their database in the user's data
//! directory, because the package directory is read-only.

use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent};

const DEFAULT_HOME: &str = "/home/mutaal/Documents/Default Project/XeRa-2.0";
const ADDR: &str = "127.0.0.1:8787";

struct Backend(Mutex<Option<Child>>);

fn home(app: &tauri::AppHandle) -> PathBuf {
    if let Ok(explicit) = std::env::var("XERA_HOME") {
        return PathBuf::from(explicit);
    }
    // A source checkout always wins over a sidecar left beside the binary by
    // a packaging run, otherwise editing the repo would silently execute the
    // last packaged copy.
    let checkout = Path::new(DEFAULT_HOME);
    if checkout.join("server/hera/main.py").exists() {
        return checkout.to_path_buf();
    }
    if let Ok(resources) = app.path().resource_dir() {
        let sidecar = resources.join("sidecar");
        if sidecar.join("server/hera/main.py").exists() {
            return sidecar;
        }
    }
    PathBuf::from(DEFAULT_HOME)
}

/// Writable state directory for an installed build. A source checkout keeps
/// everything inside the repo.
fn state_dir() -> PathBuf {
    if let Ok(explicit) = std::env::var("HERA_DATA_DIR") {
        return PathBuf::from(explicit);
    }
    let base = std::env::var("XDG_DATA_HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|_| {
            PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| ".".into())).join(".local/share")
        });
    let dir = base.join("xera-state");
    let _ = std::fs::create_dir_all(&dir);
    dir
}

fn migrate_installed_state(root: &Path) {
    if server_alive() {
        return;
    }
    let state = state_dir();
    let target = state.join("hera.db");
    if target.exists() {
        return;
    }
    let _ = std::fs::create_dir_all(&state);
    for suffix in ["", "-wal", "-shm"] {
        let old = root.join(format!("server/data/hera.db{suffix}"));
        if old.exists() {
            let _ = std::fs::copy(old, state.join(format!("hera.db{suffix}")));
        }
    }
}

fn server_alive() -> bool {
    ADDR.parse()
        .ok()
        .and_then(|addr| TcpStream::connect_timeout(&addr, Duration::from_millis(300)).ok())
        .is_some()
}

fn spawn_backend(root: &Path, installed: bool) -> Option<Child> {
    if server_alive() {
        return None;
    }
    let python = root.join("server/.venv/bin/python");
    let mut command = Command::new(&python);
    command
        .args(["-m", "uvicorn", "hera.main:app", "--host", "127.0.0.1", "--port", "8787"])
        .current_dir(root.join("server"));

    if installed {
        // The package tree is read-only, so state lives with the user. The
        // bundled voice is addressed explicitly for the same reason.
        command.env("HERA_DATA_DIR", state_dir());
        let voice = root.join("data/voices/en_US-lessac-medium.onnx");
        if voice.exists() {
            command.env("HERA_TTS_VOICE", voice);
        }
        let xeno_voice = root.join("data/voices/en_US-ryan-medium.onnx");
        if xeno_voice.exists() {
            command.env("HERA_XENO_TTS_VOICE", xeno_voice);
        }
        // Downloaded models live in the user cache so reinstalling the app
        // never re-downloads the embedder.
        let cache = std::env::var("XDG_CACHE_HOME")
            .map(std::path::PathBuf::from)
            .unwrap_or_else(|_| {
                std::path::PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| ".".into()))
                    .join(".cache")
            })
            .join("xera")
            .join("models");
        let _ = std::fs::create_dir_all(&cache);
        command.env("HERA_EMBEDDING_CACHE_DIR", cache);
    }

    command.spawn().ok()
}

/// A borderless, transparent window that is only the avatar: no chat, no
/// panels, nothing behind her. It is a normal window, so the window manager
/// can move it to any desktop or workspace.
fn encode_component(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for byte in value.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(byte as char)
            }
            _ => out.push_str(&format!("%{byte:02X}")),
        }
    }
    out
}

fn avatar_url(session_id: Option<&str>, agent: &str) -> String {
    let mut url = String::from("http://127.0.0.1:8787/?avatar=1");
    if let Some(id) = session_id.map(str::trim).filter(|id| !id.is_empty()) {
        url.push_str("&session_id=");
        url.push_str(&encode_component(id));
    }
    url.push_str("&agent=");
    url.push_str(if agent == "xeno" { "xeno" } else { "hera" });
    url
}

fn normalize_agent(agent: Option<&str>) -> &str {
    match agent {
        Some("xeno") => "xeno",
        _ => "hera",
    }
}

/// Point an existing floating window at a chat and companion. Navigation only
/// happens when the target actually changed, so a plain show is cheap.
fn apply_avatar_target(window: &tauri::WebviewWindow, session_id: Option<&str>, agent: &str) {
    let title = if agent == "xeno" { "Xeno" } else { "Hera" };
    let _ = window.set_title(title);
    if let Ok(url) = avatar_url(session_id, agent).parse::<tauri::Url>() {
        let changed = window
            .url()
            .map(|current| current.as_str() != url.as_str())
            .unwrap_or(true);
        if changed {
            let _ = window.navigate(url);
        }
    }
}

#[tauri::command]
fn open_avatar_window(
    app: tauri::AppHandle,
    session_id: Option<String>,
    agent: Option<String>,
) -> Result<(), String> {
    let agent = normalize_agent(agent.as_deref());
    let title = if agent == "xeno" { "Xeno" } else { "Hera" };

    if let Some(existing) = app.get_webview_window("avatar") {
        apply_avatar_target(&existing, session_id.as_deref(), agent);
        let _ = existing.show();
        let _ = existing.set_focus();
        return Ok(());
    }

    let url = avatar_url(session_id.as_deref(), agent)
        .parse::<tauri::Url>()
        .map_err(|error| error.to_string())?;
    WebviewWindowBuilder::new(&app, "avatar", WebviewUrl::External(url))
        .title(title)
        .inner_size(460.0, 760.0)
        .min_inner_size(260.0, 380.0)
        .decorations(false)
        .transparent(true)
        .skip_taskbar(true)
        .resizable(true)
        .build()
        .map_err(|error| error.to_string())?;
    Ok(())
}

/// Keep an already-open floating window in step with the main window. Never
/// creates one: the explicit "own window" button owns that decision.
#[tauri::command]
fn sync_avatar_window(
    app: tauri::AppHandle,
    session_id: Option<String>,
    agent: Option<String>,
) -> bool {
    let agent = normalize_agent(agent.as_deref());
    match app.get_webview_window("avatar") {
        Some(existing) => {
            apply_avatar_target(&existing, session_id.as_deref(), agent);
            true
        }
        None => false,
    }
}

#[tauri::command]
fn close_avatar_window(window: tauri::Window) -> Result<(), String> {
    window.close().map_err(|error| error.to_string())
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            open_avatar_window,
            close_avatar_window,
            sync_avatar_window
        ])
        .setup(|app| {
            let root = home(&app.handle().clone());
            let installed = root != Path::new(DEFAULT_HOME);
            if installed {
                migrate_installed_state(&root);
            }
            let child = spawn_backend(&root, installed);
            app.manage(Backend(Mutex::new(child)));

            // Give the service a moment to bind before the window requests it.
            for _ in 0..80 {
                if server_alive() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(250));
            }

            // Starting with XERA_AVATAR=1 opens her own window immediately.
            if std::env::var("XERA_AVATAR").is_ok() {
                let _ = open_avatar_window(app.handle().clone(), None, None);
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::Destroyed = event {
                // Closing the floating avatar must not stop the service the
                // main window is still using.
                if window.label() != "main" {
                    return;
                }
                if let Some(state) = window.app_handle().try_state::<Backend>() {
                    if let Ok(mut guard) = state.0.lock() {
                        if let Some(mut child) = guard.take() {
                            let _ = child.kill();
                        }
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("failed to run XeRa");
}
