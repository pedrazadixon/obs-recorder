"""Application controller that wires UI and OBS service together.

The controller owns a persistent Tk root, a background worker thread that
performs OBS operations, and a queue consumed from the UI thread. All Tk
updates happen on the UI thread; the worker only emits messages.
"""

from __future__ import annotations

import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import tkinter as tk

from . import obs_service, thumbnails
from .models import MonitorInfo, MonitorSelection, RecordingState
from .ui import (
    ConfirmDialog,
    LoadingOverlay,
    MonitorPickerOverlay,
    RecordingIndicator,
    StoppingOverlay,
)


# ---------------------------------------------------------------------------
# Worker -> UI messages
# ---------------------------------------------------------------------------

@dataclass
class ProgressMsg:
    text: str


@dataclass
class AskToCloseMsg:
    title: str
    message: str
    yes_label: str = "Yes"
    no_label: str = "No"
    answer: bool = False
    event: threading.Event = field(default_factory=threading.Event)


@dataclass
class PickRequestMsg:
    monitors: list[MonitorInfo]
    thumbnails: dict[int, bytes] = field(default_factory=dict)
    all_thumbnail: Optional[bytes] = None
    selection: Optional[MonitorSelection] = None
    event: threading.Event = field(default_factory=threading.Event)


@dataclass
class RecStartedMsg:
    pass


@dataclass
class RecFailedMsg:
    message: str


@dataclass
class StopRequestedMsg:
    """User clicked Stop on the recording overlay; begin OBS teardown."""


@dataclass
class StopProgressMsg:
    """Periodic update for the "Stopping recording" overlay."""
    text: str


@dataclass
class StopCompleteMsg:
    """Emitted once OBS has been fully torn down after a user-initiated stop."""
    pass


@dataclass
class ErrorMsg:
    message: str


@dataclass
class QuitMsg:
    pass


# ---------------------------------------------------------------------------
# Controller
# ---------------------------------------------------------------------------

class AppController:
    """High-level orchestrator.

    Flow:
        1. Detect pre-existing OBS and ask the user via :class:`AskToCloseMsg`.
        2. Launch OBS + connect WebSocket + configure session.
        3. Show a single-click monitor picker.
        4. Apply the chosen selection and start recording.
        5. Show the recording overlay until the user stops or OBS dies.
    """

    POLL_MS = 50

    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()

        self._msg_queue: "queue.Queue[Any]" = queue.Queue()
        self._closed = False
        self._recording_overlay: Optional[RecordingIndicator] = None
        self._loading: Optional[LoadingOverlay] = None
        self._stopping_overlay: Optional[StoppingOverlay] = None
        self._stopping = False

        # Session state populated by the worker.
        self.client: Any = None
        self.obs_process: Any = None
        self.monitors: list[MonitorInfo] = []
        self.mic_devices: list = []
        self.output_devices: list = []
        self.min_x: int = 0
        self.min_y: int = 0
        self.canvas_width: int = 0
        self.canvas_height: int = 0

        self._worker: Optional[threading.Thread] = None

        self.root.after(self.POLL_MS, self._drain_queue)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self) -> None:
        self._start_worker(self._workflow)
        self.root.mainloop()

    # ------------------------------------------------------------------
    # Worker dispatch
    # ------------------------------------------------------------------

    def _start_worker(self, target: Callable[[], None]) -> None:
        def runner() -> None:
            try:
                target()
            except Exception as err:  # pylint: disable=broad-except
                traceback.print_exc()
                self._emit(ErrorMsg(message=str(err)))
            finally:
                self._emit(QuitMsg())

        self._worker = threading.Thread(target=runner, daemon=True)
        self._worker.start()

    def _emit(self, msg: Any) -> None:
        self._msg_queue.put(msg)

    # ------------------------------------------------------------------
    # Workflow (runs in worker thread)
    # ------------------------------------------------------------------

    def _workflow(self) -> None:
        # 1. Existing OBS detection.
        self._emit(ProgressMsg("Checking OBS status..."))
        state = obs_service.detect_obs_state()

        if state != RecordingState.NOT_RUNNING:
            if not self._ask_to_close_obs(state):
                self._emit(ProgressMsg("Closing application."))
                return
            self._close_external_obs(state)

        # 2. Launch OBS.
        self._emit(ProgressMsg("Starting OBS..."))
        self.obs_process = obs_service.start_obs(
            ["--minimize-to-tray", "--disable-shutdown-check", "--disable-updater"]
        )

        # 3. Connect WebSocket.
        client = obs_service.wait_for_obs(
            obs_service.OBS_HOST,
            obs_service.OBS_PORT,
            obs_service.OBS_PASSWORD,
            on_progress=lambda attempt, total: self._emit(
                ProgressMsg(f"Connecting to OBS ({attempt}/{total})...")
            ),
        )
        self.client = client

        # 4. Prepare the session on this single OBS instance: create/activate
        #    the profile, collection and (empty) scene, and discover devices +
        #    monitors. No restart — the scene is populated later for exactly
        #    what the user picks.
        mic_devices, output_devices, monitors = obs_service.prepare_session(
            client,
            on_progress=lambda text: self._emit(ProgressMsg(text)),
        )
        self.monitors = monitors
        self.mic_devices = mic_devices
        self.output_devices = output_devices

        # 5. Capture thumbnails of each monitor and the full desktop in a single pass.
        self._emit(ProgressMsg("Capturing screen previews..."))
        monitor_thumbnails, all_thumbnail = thumbnails.capture_all_monitors(monitors)

        # 6. Wait for the user to pick a monitor.
        pick = PickRequestMsg(
            monitors=monitors,
            thumbnails=monitor_thumbnails,
            all_thumbnail=all_thumbnail,
        )
        self._emit(pick)
        pick.event.wait()
        selection = pick.selection
        if selection is None:
            self._emit(ProgressMsg("Cancelled by user."))
            return

        # 7. Configure the scene for the chosen target and start recording.
        self._apply_selection(selection)

    def _apply_selection(self, selection: MonitorSelection) -> None:
        """Configure the (empty) scene for the chosen target and start recording."""
        client = self.client
        if client is None:
            self._emit(RecFailedMsg(message="OBS is not connected."))
            return

        try:
            if selection.is_all:
                self._emit(ProgressMsg("Configuring all screens..."))
                min_x, min_y, canvas_w, canvas_h = obs_service.apply_all_monitors(
                    client, self.monitors, self.mic_devices, self.output_devices)
                self.min_x = min_x
                self.min_y = min_y
                self.canvas_width = canvas_w
                self.canvas_height = canvas_h
            else:
                monitor = next(
                    (m for m in self.monitors if m.index == selection.monitor_index),
                    None,
                )
                if monitor is None:
                    raise RuntimeError("Selected monitor not found.")
                self._emit(ProgressMsg(f"Configuring monitor {monitor.index + 1}..."))
                canvas_w, canvas_h = obs_service.apply_single_monitor(
                    client, monitor, self.mic_devices, self.output_devices)
                self.canvas_width = canvas_w
                self.canvas_height = canvas_h
                self.min_x = 0
                self.min_y = 0
                self.monitors = [monitor]

            self._emit(ProgressMsg("Starting recording..."))
            if not obs_service.start_recording(client):
                self._emit(RecFailedMsg(message="OBS refused to start recording."))
                return
            self._emit(RecStartedMsg())
        except Exception as err:  # pylint: disable=broad-except
            traceback.print_exc()
            self._emit(RecFailedMsg(message=str(err)))

    # ------------------------------------------------------------------
    # Existing OBS handling
    # ------------------------------------------------------------------

    def _ask_to_close_obs(self, state: RecordingState) -> bool:
        if state == RecordingState.RUNNING_RECORDING:
            title = "OBS is recording"
            message = (
                "OBS is currently open and recording.\n\n"
                "Stop recording and close OBS to continue?"
            )
        elif state == RecordingState.RUNNING_IDLE:
            title = "OBS is open"
            message = "OBS is currently open.\n\nClose OBS to continue?"
        else:
            title = "OBS detected"
            message = (
                "OBS appears to be running, but its state could not be read.\n\n"
                "Close OBS to continue?"
            )
        ask = AskToCloseMsg(title=title, message=message)
        self._emit(ask)
        ask.event.wait()
        return ask.answer

    def _close_external_obs(self, state: RecordingState) -> None:
        self._emit(ProgressMsg("Closing existing OBS..."))
        client = None
        try:
            client = obs_service.obsws.ReqClient(
                host=obs_service.OBS_HOST,
                port=obs_service.OBS_PORT,
                password=obs_service.OBS_PASSWORD,
                timeout=5,
            )
        except Exception:
            client = None

        if client is not None:
            try:
                if state == RecordingState.RUNNING_RECORDING:
                    try:
                        client.stop_record()
                    except Exception:
                        pass
                    time.sleep(2)
            finally:
                try:
                    client.disconnect()
                except Exception:
                    pass

        # Wait for OBS to exit gracefully; fall back to kill if necessary.
        for _ in range(15):
            if not obs_service.is_obs_process_running():
                return
            time.sleep(1)
        obs_service.kill_external_obs_processes()

    # ------------------------------------------------------------------
    # UI handlers
    # ------------------------------------------------------------------

    def _drain_queue(self) -> None:
        if self._closed:
            return
        try:
            while True:
                msg = self._msg_queue.get_nowait()
                self._handle_message(msg)
        except queue.Empty:
            pass
        finally:
            if not self._closed:
                self.root.after(self.POLL_MS, self._drain_queue)

    def _handle_message(self, msg: Any) -> None:
        if isinstance(msg, ProgressMsg):
            self._on_progress(msg.text)
        elif isinstance(msg, AskToCloseMsg):
            self._on_ask(msg)
        elif isinstance(msg, PickRequestMsg):
            self._on_pick(msg)
        elif isinstance(msg, RecStartedMsg):
            self._on_rec_started()
        elif isinstance(msg, RecFailedMsg):
            self._on_rec_failed(msg)
        elif isinstance(msg, StopRequestedMsg):
            self._request_stop_recording()
        elif isinstance(msg, StopProgressMsg):
            self._on_stop_progress(msg)
        elif isinstance(msg, StopCompleteMsg):
            self._on_stop_complete()
        elif isinstance(msg, ErrorMsg):
            self._on_error(msg)
        elif isinstance(msg, QuitMsg):
            self._on_quit()

    def _on_progress(self, text: str) -> None:
        if self._loading is None:
            self._loading = LoadingOverlay(self.root)
        self._loading.set_message(text)

    def _on_ask(self, msg: AskToCloseMsg) -> None:
        try:
            self._close_loading()
        except Exception:
            pass
        dialog = ConfirmDialog(self.root, msg.title, msg.message,
                               yes_label=msg.yes_label, no_label=msg.no_label)
        result = dialog.show()
        msg.answer = result
        msg.event.set()

    def _on_pick(self, msg: PickRequestMsg) -> None:
        self._close_loading()
        overlay = MonitorPickerOverlay(
            self.root,
            msg.monitors,
            thumbnails=msg.thumbnails,
            all_thumbnail=msg.all_thumbnail,
        )
        selection = overlay.show()
        msg.selection = selection
        msg.event.set()

    def _on_rec_started(self) -> None:
        self._close_loading()
        self._show_recording_indicator()

    def _on_rec_failed(self, msg: RecFailedMsg) -> None:
        self._close_loading()
        ConfirmDialog(self.root, "Recording failed", msg.message,
                      yes_label="Close", no_label="Close").show()
        self._emit(QuitMsg())

    def _on_error(self, msg: ErrorMsg) -> None:
        self._close_loading()
        ConfirmDialog(self.root, "Unexpected error", msg.message,
                      yes_label="Close", no_label="Close").show()
        self._emit(QuitMsg())

    def _on_quit(self) -> None:
        if self._recording_overlay is not None:
            # The overlay is still running; let it drive the shutdown.
            return
        if self._stopping:
            # OBS teardown is in progress; the StopCompleteMsg handler will
            # quit the root once it finishes.
            return
        self._cleanup_and_quit()

    # ------------------------------------------------------------------
    # Recording overlay
    # ------------------------------------------------------------------

    def _show_recording_indicator(self) -> None:
        def stop_fn() -> None:
            # Invoked from the UI thread (button click). Forward via the
            # message queue so the worker can be launched exactly once and
            # the controller's mainloop keeps processing events.
            self._emit(StopRequestedMsg())

        def crash_fn() -> None:
            # OBS died while the overlay was visible; tear things down and
            # ask the controller to quit.
            self._emit(RecFailedMsg(message="OBS exited unexpectedly."))

        def check_fn() -> bool:
            return (obs_service.is_process_alive(self.obs_process)
                    and obs_service.is_obs_recording(self.client))

        def make_stopping_overlay() -> StoppingOverlay:
            return StoppingOverlay(self.root)

        self._recording_overlay = RecordingIndicator(
            self.root,
            stop_fn=stop_fn,
            check_fn=check_fn,
            crash_fn=crash_fn,
            stopping_overlay_factory=make_stopping_overlay,
        )
        # The overlay lives until the controller destroys it (after OBS is
        # fully torn down). No blocking mainloop here: the controller's
        # mainloop keeps running and drains messages in the background.

    def _request_stop_recording(self) -> None:
        """Triggered from the UI thread by the recording overlay.

        Spawns a worker that performs the actual ``stop_record`` +
        ``safe_close_obs`` work so the UI thread can keep the StoppingOverlay
        alive while OBS is being torn down.
        """
        if self._stopping:
            return
        self._stopping = True
        self._start_worker(self._stop_recording_workflow)

    def _stop_recording_workflow(self) -> None:
        """Worker body: gracefully stop OBS while emitting progress updates."""
        self._emit(StopProgressMsg("Stopping recording..."))
        client = self.client
        process = self.obs_process
        try:
            if client is not None:
                self._emit(StopProgressMsg("Requesting OBS to stop recording..."))
                try:
                    client.stop_record()
                except Exception as err:
                    print(f"Could not stop recording via WebSocket: {err}")
                # Wait for OBS to actually finish the recording.
                self._emit(StopProgressMsg("Finalizing recording file..."))
                time.sleep(2)
                try:
                    client.disconnect()
                except Exception:
                    pass
                self.client = None

            self._emit(StopProgressMsg("Closing OBS..."))
            obs_service.terminate_process(process)
        finally:
            try:
                obs_service.delete_sentinel()
            except Exception:
                pass
            self.obs_process = None
            self._emit(StopCompleteMsg())

    def _on_stop_progress(self, msg: StopProgressMsg) -> None:
        if self._stopping_overlay is None:
            return
        self._stopping_overlay.set_message(msg.text)

    def _on_stop_complete(self) -> None:
        overlay = self._stopping_overlay
        self._stopping_overlay = None
        if overlay is not None:
            try:
                overlay.close()
            except Exception:
                pass
        # Tear down the recording overlay (no mainloop to quit; it's just a
        # Toplevel now).
        if self._recording_overlay is not None:
            try:
                self._recording_overlay.destroy()
            except Exception:
                pass
            self._recording_overlay = None
        # Quit the app for real.
        self._closed = True
        try:
            self.root.quit()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def _cleanup_and_quit(self) -> None:
        if self._closed:
            return
        self._closed = True
        obs_service.safe_close_obs(self.client, self.obs_process,
                                   delete_sentinel_folder=True,
                                   kill_stray_processes=False)
        try:
            self.root.quit()
        except tk.TclError:
            pass

    def _close_loading(self) -> None:
        if self._loading is not None:
            self._loading.close()
            self._loading = None


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    controller = AppController()
    controller.run()


if __name__ == "__main__":
    main()
