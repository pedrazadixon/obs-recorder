# OBS-Recorder

> **One click. One screen. Recording.**

A Windows desktop recorder built for those moments when you suddenly need to record a meeting, a demo, or a call **right now** and don't have time to fight with encoder settings, scene collections, or 47 menus.

Most "record screen" tools make you: open the app, create a scene, add a source, pick the right monitor, configure audio, change the output path, *then* hit record. By the time you're ready, the moment you wanted to capture is gone.

**OBS-Recorder** strips all of that away. The whole workflow is:

1. **Open the app.**
2. **Click the screen you want to record.**
3. **Recording starts.**

That's it. A portable OBS Studio is launched in the background, a dedicated profile + scene collection + scene is created automatically, audio devices are picked up from OBS, and the chosen monitor is captured at 24 fps. When you're done, click the red **Stop** overlay and the app tears OBS down cleanly.

Under the hood it is a small Tkinter UI on top of a portable [OBS Studio](https://obsproject.com/) instance, wired together through a thread-safe message queue. It is built with [Nuitka](https://nuitka.net/) so it ships as a single self-contained directory with no console window.

---

## Why this exists

This is a tool for **my daily use**. A lot of the time I am already on an online meeting and realise I should be recording locally — for my own notes, for sharing later, for compliance, whatever. In that situation a normal screen recorder gets in the way:

- It takes too many clicks to start.
- It fights you over scenes, sources, audio routing.
- It leaves a half-configured OBS sitting in your taskbar afterwards.

`obs-recorder` is built to make "start recording **now**" feel like the same muscle memory as taking a screenshot. Open → pick → done.

---

## Features

- **Three-step workflow** — open, pick a screen, record. Nothing else to click.
- **Single-click monitor picker** — preview thumbnails of each monitor and of the full virtual desktop, captured via `PIL.ImageGrab` with per-monitor DPI awareness.
- **Auto-configured OBS session** — creates a dedicated `_Auto Recording` profile, scene collection and scene, configures the `monitor_capture` source automatically, and resets the scene every run so the previous session never leaks into the next one.
- **Audio "just works"** — default mic and output device are discovered from OBS and added to the scene automatically.
- **Graceful OBS handling** — if an existing OBS instance is detected (recording or idle), the app asks whether to close it before launching a fresh session, so you never end up with two OBS processes.
- **Clean teardown** — when you hit Stop, the recording is finalised, OBS is closed, and the sentinel folder is removed. Nothing left behind.
- **Threaded architecture** — all OBS work runs on a worker thread; the Tk UI is updated only through a thread-safe message queue, drained every 50 ms on the UI thread.
- **Packaged with [Nuitka](https://nuitka.net/)** — builds a standalone `main.dist/` directory with no console window, ready to double-click.

---

## Requirements

- **OS:** Windows (uses `obs64.exe`, Win32 DPI awareness, and `PIL.ImageGrab`).
- **Python:** ≥ 3.13 (declared in `pyproject.toml`).
- **[uv](https://docs.astral.sh/uv/):** used for dependency management and running scripts.
- **Portable OBS Studio:** expected at `OBS-Studio/bin/64bit/obs64.exe` (the repo ships with one in `OBS-Studio/`, but you can swap it for your own build).

---

## Project layout

```
obs-recorder/
├── main.py                 # Thin entry point; reconfigures stdio and calls AppController.main()
├── pyproject.toml          # Project metadata and dependencies
├── uv.lock                 # Locked dependency graph
├── _run.bat                # Convenience launcher (`uv run main.py`)
├── _build.bat              # Convenience Nuitka build script
├── obs_recorder/
│   ├── app.py              # AppController: orchestrates the workflow and message queue
│   ├── models.py           # Dataclasses: MonitorInfo, MonitorSelection, RecordingState, SessionState
│   ├── obs_service.py      # OBS process launch, WebSocket client, profile/scene/source setup
│   ├── thumbnails.py       # Multi-monitor thumbnail capture via PIL + Win32 DPI awareness
│   └── ui.py               # Tkinter overlays (loading, picker, recording, stopping, confirm)
├── tests/
│   ├── test_obs_service.py # Geometry and canvas-calculation unit tests
│   └── test_thumbnails.py  # Thumbnail capture tests
├── OBS-Studio/             # Portable OBS Studio bundle (used at runtime)
├── main.build/             # Nuitka build artifacts (generated)
└── main.dist/              # Nuitka standalone output (generated)
```

---

## Installation

Clone the repository and let `uv` resolve the lockfile:

```powershell
git clone <your-fork-url> obs-recorder
cd obs-recorder
uv sync
```

`uv` will create a local `.venv` with Python 3.13, `nuitka`, `obsws-python`, and `pillow`.

---

## Running

### Daily use (after building)

Once you have built the standalone bundle (see below), recording is a **double-click**:

1. Double-click `main.dist/main.exe`.
2. If OBS is already running, confirm you want to close it.
3. Pick the screen you want to record.
4. Recording starts. A red **Stop** overlay appears.
5. Click **Stop** when you're done.

Total time from double-click to recording: a few seconds.

### From a development shell

```powershell
_run.bat
```

This is equivalent to `uv run main.py`. The app will:

1. Check whether OBS is already running. If it is, you'll be asked to close it.
2. Launch the portable OBS from `OBS-Studio/bin/64bit/obs64.exe`.
3. Wait for the WebSocket on `127.0.0.1:4455` (password `123456`).
4. Create the `_Auto Recording` profile, scene collection and scene.
5. Show a monitor picker. Pick **one monitor** or **All monitors**.
6. Start recording and show a red **Stop** overlay.
7. When you stop, OBS is gracefully shut down (recording stopped, process closed, sentinel folder removed).

### Direct invocation

```powershell
uv run python main.py
```

---

## Building a standalone executable

This is the recommended way to use the app day-to-day — build once, then double-click to record.

```powershell
_build.bat
```

The equivalent command is:

```powershell
uv run python -m nuitka --standalone main.py --enable-plugin=tk-inter --windows-console-mode=disable
```

The compiled output lands in `main.dist/` (with intermediate files in `main.build/`). The `--enable-plugin=tk-inter` flag is required because the UI is built on Tkinter.

> **Note:** the standalone bundle assumes the `OBS-Studio/` folder is present alongside the executable (the OBS subprocess is launched from disk, not embedded). Either keep the whole build directory together, or copy `OBS-Studio/` next to the executable.

---

## Configuration

Most constants live in [obs_recorder/obs_service.py](obs_recorder/obs_service.py) and can be tweaked to fit your environment:

| Constant                                                | Default                | Purpose                                                                 |
| ------------------------------------------------------- | ---------------------- | ----------------------------------------------------------------------- |
| `OBS_DIR`                                               | `OBS-Studio/bin/64bit` | Portable OBS location.                                                  |
| `OBS_EXE`                                               | `obs64.exe`            | OBS executable name.                                                    |
| `OBS_HOST` / `OBS_PORT`                                 | `127.0.0.1` / `4455`   | WebSocket target.                                                       |
| `OBS_PASSWORD`                                          | `123456`               | WebSocket password — must match what `obs64.exe` is configured with.    |
| `PROFILE_NAME` / `SCENE_COLLECTION_NAME` / `SCENE_NAME` | `_Auto Recording`      | Names OBS will use for the auto-created profile, collection, and scene. |
| `FPS`                                                   | `24`                   | Recording frame rate.                                                   |
| `RESET_SCENE_EACH_RUN`                                  | `True`                 | Whether the scene is wiped on every run.                                |

---

## Architecture

### Threading model

The app is built around **one `tk.Tk()` root** ([`AppController.root`](obs_recorder/app.py)) and **one worker thread**:

- The UI thread runs `root.mainloop()` and drains a message queue (`_msg_queue`) every 50 ms via `root.after`.
- The worker thread runs the OBS workflow and only emits dataclass messages (`ProgressMsg`, `PickRequestMsg`, `RecStartedMsg`, `RecFailedMsg`, `StopRequestedMsg`, `StopProgressMsg`, `StopCompleteMsg`, `AskToCloseMsg`, `ErrorMsg`, `QuitMsg`).
- All Tk widgets are created and destroyed **only** on the UI thread. Overlays (`LoadingOverlay`, `MonitorPickerOverlay`, `RecordingIndicator`, `StoppingOverlay`, `ConfirmDialog`) are `Toplevel`s of the root.

> **Do not create a second `tk.Tk()`** — it blocks the main `mainloop()` and deadlocks message handlers.

### Workflow

1. **Detect OBS** — `obs_service.detect_obs_state()` returns whether OBS is not running, idle, recording, or in an unknown state.
2. **Ask to close** (if needed) — `AskToCloseMsg` is queued; the UI shows a `ConfirmDialog`. The worker blocks on the embedded `threading.Event` until the user answers.
3. **Launch OBS** — `obs_service.start_obs()` spawns `obs64.exe` with `--minimize-to-tray --disable-shutdown-check --disable-updater`.
4. **Wait for WebSocket** — `obs_service.wait_for_obs()` polls until the API is reachable.
5. **Prepare session** — `obs_service.prepare_session()` creates/activates the profile, scene collection, and (empty) scene, and discovers audio devices and monitors.
6. **Thumbnail capture** — `thumbnails.capture_all_monitors()` returns a thumbnail per monitor plus one for the full virtual desktop.
7. **Pick monitor** — `PickRequestMsg` carries the monitors and thumbnails; the UI shows `MonitorPickerOverlay` and the worker blocks on its event.
8. **Apply selection** — `obs_service.apply_single_monitor()` or `apply_all_monitors()` populates the scene with a `monitor_capture` source plus the audio sources, then `StartRecord` is invoked.
9. **Recording overlay** — `RecordingIndicator` shows a red **Stop** button. Clicking it emits `StopRequestedMsg`; the worker stops the recording, closes OBS, removes the sentinel folder, and emits `StopCompleteMsg`.

### Modules

| Module                                                     | Responsibility                                                                                              |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| [obs_recorder/app.py](obs_recorder/app.py)                 | `AppController` — owns the root, the worker thread, and the message queue. Defines the message dataclasses. |
| [obs_recorder/obs_service.py](obs_recorder/obs_service.py) | OBS subprocess lifecycle, WebSocket setup, profile/scene/source configuration, and clean shutdown.          |
| [obs_recorder/thumbnails.py](obs_recorder/thumbnails.py)   | Per-monitor thumbnail capture with Win32 per-monitor DPI awareness (`SetThreadDpiAwarenessContext(-4)`).    |
| [obs_recorder/ui.py](obs_recorder/ui.py)                   | All Tkinter overlays and the shared `Palette`.                                                              |
| [obs_recorder/models.py](obs_recorder/models.py)           | Typed dataclasses shared across the app.                                                                    |

---

## Testing

```powershell
uv run python -m unittest discover tests
```

The tests cover geometry helpers, canvas calculations, and thumbnail capture for the parts that do not require a running OBS instance.

---

## Troubleshooting

- **“OBS is not connected”** — the WebSocket couldn't be reached on `127.0.0.1:4455`. Make sure `OBS_PASSWORD` in `obs_service.py` matches the password configured in the portable OBS under **Tools → WebSocket Server Settings**.
- **Black thumbnails for non-primary monitors** — Windows DPI scaling quirks. The app already calls `SetThreadDpiAwarenessContext`; if you still see black thumbnails, check that the system scale per monitor is consistent.
- **Build fails with `tkinter` errors** — the `tk-inter` Nuitka plugin is required and is already passed in `_build.bat`.
- **The UI freezes on startup** — almost always a second `tk.Tk()` was created somewhere. There must be exactly one root, owned by `AppController`.

---

## License

Add your license of choice here (e.g., MIT, Apache-2.0).

---

## Design notes

A few things that are intentional and worth knowing if you want to modify the app:

- **One `tk.Tk()`, one worker thread, one message queue.** All Tk widgets are created and destroyed on the UI thread; the worker only emits dataclass messages. Do not create a second `tk.Tk()` — it deadlocks the main `mainloop()`.
- **The scene is fully reset on every run.** This is the whole point of "no leftover config from last time".
- **The OBS binary is portable and on disk**, not embedded. The trade-off is that the app needs `OBS-Studio/` next to the executable, but the upside is that updating OBS is a folder replacement.
- **The hot path is the meeting-panic case.** If you add any feature, ask yourself first: "does this add a click to the open → pick → record flow?". If yes, gate it behind a setting or a mode.
