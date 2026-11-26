//! XeRa desktop shell.
//!
//! Starts the Python service if it is not already listening, then opens one
//! native window on it. Closing the window stops the service it started.

use std::net::TcpStream;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{Manager, WindowEvent};

const DEFAULT_HOME: &str = "/home/mutaal/Documents/Default Project/XeRa-2.0";
const ADDR: &str = "127.0.0.1:8787";

struct Backend(Mutex<Option<Child>>);

fn home() -> String {
    std::env::var("XERA_HOME").unwrap_or_else(|_| DEFAULT_HOME.to_string())
}

fn server_alive() -> bool {
    ADDR.parse()
        .ok()
        .and_then(|addr| TcpStream::connect_timeout(&addr, Duration::from_millis(300)).ok())
        .is_some()
}

fn spawn_backend() -> Option<Child> {
    if server_alive() {
        return None;
    }
    let root = home();
    let uvicorn = format!("{root}/server/.venv/bin/uvicorn");
    Command::new(uvicorn)
        .args(["hera.main:app", "--host", "127.0.0.1", "--port", "8787"])
        .current_dir(format!("{root}/server"))
        .spawn()
        .ok()
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let child = spawn_backend();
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
