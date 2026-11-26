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

use tauri::{Manager, WindowEvent};

const DEFAULT_HOME: &str = "/home/mutaal/Documents/Default Project/XeRa-2.0";
const ADDR: &str = "127.0.0.1:8787";

struct Backend(Mutex<Option<Child>>);

fn home(app: &tauri::AppHandle) -> PathBuf {
    if let Ok(explicit) = std::env::var("XERA_HOME") {
        return PathBuf::from(explicit);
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
    let dir = base.join("xera");
    let _ = std::fs::create_dir_all(&dir);
    dir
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

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let root = home(&app.handle().clone());
            let installed = root != Path::new(DEFAULT_HOME);
            let child = spawn_backend(&root, installed);
            app.manage(Backend(Mutex::new(child)));

            // Give the service a moment to bind before the window requests it.
            for _ in 0..80 {
                if server_alive() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(250));
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::Destroyed = event {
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
