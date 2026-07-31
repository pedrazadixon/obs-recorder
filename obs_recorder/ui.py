"""Tkinter views for obs-recorder.

This module exposes:

- :class:`BaseOverlay`: shared visual palette and helpers.
- :class:`ConfirmDialog`: modal dialog shown when OBS is already running.
- :class:`LoadingOverlay`: progress overlay shown during initial setup.
- :class:`StoppingOverlay`: progress overlay shown while the recording is being stopped.
- :class:`MonitorPickerOverlay`: single-click monitor selection overlay.
- :class:`RecordingIndicator`: the existing recording overlay (relocated).
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
from typing import Callable, Optional

from .models import MonitorInfo, MonitorSelection


# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------

class Palette:
    BG = "#0d1117"
    BG_BORDER = "#e63946"
    FG_REC = "#e63946"
    FG_REC_DIM = "#5c1620"
    FG_TIME = "#edf2f4"
    BTN_BG = "#e63946"
    BTN_FG = "#ffffff"
    BG_DIALOG = "#161b22"
    FG_DIALOG = "#edf2f4"
    BTN_NEUTRAL_BG = "#21262d"
    BTN_NEUTRAL_FG = "#edf2f4"


# ---------------------------------------------------------------------------
# Confirm dialog
# ---------------------------------------------------------------------------

class ConfirmDialog:
    """Modal dialog that asks the user whether to close OBS."""

    def __init__(self, parent: tk.Tk, title: str, message: str, *, yes_label: str = "Yes",
                 no_label: str = "No"):
        self.result: Optional[bool] = None
        self._closed = False

        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.configure(bg=Palette.BG_DIALOG)
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self._on_no)

        wrap = tk.Frame(self.window, bg=Palette.BG_DIALOG, padx=24, pady=20)
        wrap.pack(fill=tk.BOTH, expand=True)

        title_label = tk.Label(
            wrap, text=title, bg=Palette.BG_DIALOG, fg=Palette.FG_DIALOG,
            font=("Segoe UI", 12, "bold"), anchor="w", justify="left",
        )
        title_label.pack(fill=tk.X, pady=(0, 8))

        msg_label = tk.Label(
            wrap, text=message, bg=Palette.BG_DIALOG, fg=Palette.FG_DIALOG,
            font=("Segoe UI", 10), anchor="w", justify="left", wraplength=440,
        )
        msg_label.pack(fill=tk.X)

        buttons = tk.Frame(wrap, bg=Palette.BG_DIALOG)
        buttons.pack(fill=tk.X, pady=(18, 0))

        no_btn = tk.Button(
            buttons, text=no_label, bg=Palette.BTN_NEUTRAL_BG, fg=Palette.BTN_NEUTRAL_FG,
            activebackground="#30363d", activeforeground="white",
            font=("Segoe UI", 10, "bold"), bd=0, padx=18, pady=6,
            cursor="hand2", command=self._on_no,
        )
        no_btn.pack(side=tk.RIGHT)

        yes_btn = tk.Button(
            buttons, text=yes_label, bg=Palette.BTN_BG, fg=Palette.BTN_FG,
            activebackground="#c1121f", activeforeground="white",
            font=("Segoe UI", 10, "bold"), bd=0, padx=18, pady=6,
            cursor="hand2", command=self._on_yes,
        )
        yes_btn.pack(side=tk.RIGHT, padx=(0, 8))

        self.window.update_idletasks()
        # Centre on parent.
        try:
            parent.update_idletasks()
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            ww = self.window.winfo_width()
            wh = self.window.winfo_height()
            self.window.geometry(f"+{px + (pw - ww) // 2}+{py + (ph - wh) // 2}")
        except Exception:
            pass

        yes_btn.focus_set()
        self.window.bind("<Return>", lambda event: self._on_yes())
        self.window.bind("<Escape>", lambda event: self._on_no())

    def _on_yes(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.result = True
        self.window.destroy()

    def _on_no(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.result = False
        self.window.destroy()

    def show(self) -> bool:
        """Block until the user dismisses the dialog and return the boolean."""
        self.window.wait_window()
        return bool(self.result)


# ---------------------------------------------------------------------------
# Loading overlay
# ---------------------------------------------------------------------------

class LoadingOverlay:
    """Overlay with a spinning indicator and a status message."""

    BAR_WIDTH = 220
    BAR_HEIGHT = 8
    FRAMES = ("\u280b", "\u2819", "\u2838", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f")

    def __init__(self, parent: tk.Tk):
        self.root = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Loading")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.95)
        self.window.configure(bg=Palette.BG_BORDER)

        win_w, win_h = 320, 140
        screen_w = parent.winfo_screenwidth()
        screen_h = parent.winfo_screenheight()
        self.window.geometry(f"{win_w}x{win_h}+{(screen_w - win_w) // 2}+{(screen_h - win_h) // 2}")

        container = tk.Frame(self.window, bg=Palette.BG, padx=18, pady=14)
        container.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        self.title_label = tk.Label(
            container, text="Preparing", bg=Palette.BG, fg=Palette.FG_TIME,
            font=("Segoe UI", 13, "bold"),
        )
        self.title_label.pack(anchor="w")

        self.message_label = tk.Label(
            container, text="Starting...", bg=Palette.BG, fg=Palette.FG_TIME,
            font=("Segoe UI", 10), anchor="w", justify="left", wraplength=win_w - 40,
        )
        self.message_label.pack(fill=tk.X, pady=(8, 12))

        self.spinner_label = tk.Label(
            container, text=self.FRAMES[0], bg=Palette.BG, fg=Palette.BG_BORDER,
            font=("Consolas", 18, "bold"),
        )
        self.spinner_label.pack(anchor="w")

        self._frame_index = 0
        self._tick()

    def _tick(self) -> None:
        try:
            self._frame_index = (self._frame_index + 1) % len(self.FRAMES)
            self.spinner_label.config(text=self.FRAMES[self._frame_index])
            self.window.after(120, self._tick)
        except tk.TclError:
            return

    def set_message(self, message: str) -> None:
        try:
            self.message_label.config(text=message)
            self.window.update_idletasks()
        except tk.TclError:
            pass

    def close(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# Stopping overlay
# ---------------------------------------------------------------------------

class StoppingOverlay:
    """Overlay shown while the recording is being stopped and OBS is torn down.

    Visually similar to :class:`LoadingOverlay` but parented to the
    application's persistent root so it survives the recording overlay being
    destroyed once the stop is complete. The caller drives its lifecycle:

    - :meth:`set_message` updates the status line.
    - :meth:`close` hides it once OBS has been fully torn down.
    """

    FRAMES = ("\u280b", "\u2819", "\u2838", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f")

    def __init__(self, owner: tk.Tk):
        self.owner = owner
        self.window = tk.Toplevel(owner)
        self.window.title("Stopping")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.95)
        self.window.configure(bg=Palette.BG_BORDER)

        win_w, win_h = 320, 140
        screen_w = owner.winfo_screenwidth()
        screen_h = owner.winfo_screenheight()
        self.window.geometry(f"{win_w}x{win_h}+{(screen_w - win_w) // 2}+{(screen_h - win_h) // 2}")

        container = tk.Frame(self.window, bg=Palette.BG, padx=18, pady=14)
        container.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        self.title_label = tk.Label(
            container, text="Stopping recording", bg=Palette.BG, fg=Palette.FG_TIME,
            font=("Segoe UI", 13, "bold"),
        )
        self.title_label.pack(anchor="w")

        self.message_label = tk.Label(
            container, text="Stopping recording...", bg=Palette.BG, fg=Palette.FG_TIME,
            font=("Segoe UI", 10), anchor="w", justify="left", wraplength=win_w - 40,
        )
        self.message_label.pack(fill=tk.X, pady=(8, 12))

        self.spinner_label = tk.Label(
            container, text=self.FRAMES[0], bg=Palette.BG, fg=Palette.BG_BORDER,
            font=("Consolas", 18, "bold"),
        )
        self.spinner_label.pack(anchor="w")

        self._frame_index = 0
        self._tick()

    def _tick(self) -> None:
        try:
            self._frame_index = (self._frame_index + 1) % len(self.FRAMES)
            self.spinner_label.config(text=self.FRAMES[self._frame_index])
            self.window.after(120, self._tick)
        except tk.TclError:
            return

    def set_message(self, message: str) -> None:
        try:
            self.message_label.config(text=message)
            self.window.update_idletasks()
        except tk.TclError:
            pass

    def close(self) -> None:
        try:
            self.window.destroy()
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# Monitor picker
# ---------------------------------------------------------------------------

class MonitorPickerOverlay:
    """Single-click monitor selector with an "All screens" option."""

    CARD_WIDTH = 320
    CARD_HEIGHT = 230
    CARD_PAD = 14

    def __init__(self, parent: tk.Tk, monitors: list[MonitorInfo],
                 thumbnails: Optional[dict[int, bytes]] = None,
                 all_thumbnail: Optional[bytes] = None):
        self.result: Optional[MonitorSelection] = None
        self._closed = False
        self._cards: list[tk.Frame] = []
        # Keep references to PhotoImage instances so Tkinter does not garbage-collect them.
        self._image_refs: list[tk.PhotoImage] = []

        self.root = parent
        self.window = tk.Toplevel(parent)
        self.window.title("Choose a screen to record")
        self.window.configure(bg=Palette.BG_DIALOG)
        self.window.attributes("-topmost", True)
        self.window.resizable(False, False)
        self.window.protocol("WM_DELETE_WINDOW", self._on_cancel)

        cols = 1 if len(monitors) <= 1 else 2
        wrap_w = self.CARD_PAD * 2 + cols * (self.CARD_WIDTH + self.CARD_PAD)
        wrap_h = self._calculate_height(len(monitors), cols)

        screen_w = parent.winfo_screenwidth()
        screen_h = parent.winfo_screenheight()
        self.window.geometry(f"{wrap_w}x{wrap_h}+{(screen_w - wrap_w) // 2}+{(screen_h - wrap_h) // 3}")

        outer = tk.Frame(self.window, bg=Palette.BG_DIALOG, padx=self.CARD_PAD, pady=self.CARD_PAD)
        outer.pack(fill=tk.BOTH, expand=True)

        title_label = tk.Label(
            outer, text="Choose a screen to record", bg=Palette.BG_DIALOG,
            fg=Palette.FG_DIALOG, font=("Segoe UI", 12, "bold"),
        )
        title_label.grid(row=0, column=0, columnspan=cols, sticky="w", pady=(0, 12))

        # "All screens" card.
        all_card = self._build_card(outer, lambda: self._submit(MonitorSelection(kind="all")),
                                    title="All screens",
                                    subtitle="Record the full desktop",
                                    detail=f"{sum(m.width for m in monitors) // 1}px composite",
                                    row=1, column=0, accent=True,
                                    thumbnail_png=all_thumbnail)
        self._cards.append(all_card)

        for i, monitor in enumerate(monitors):
            row, col = divmod(i + 1, cols)
            thumb = (thumbnails or {}).get(monitor.index)
            card = self._build_card(
                outer,
                callback=lambda m=monitor: self._submit(MonitorSelection(
                    kind="single", monitor_index=m.index, monitor_id=m.monitor_id)),
                title=f"Monitor {monitor.index + 1}",
                subtitle=monitor.name,
                detail=f"{monitor.resolution}  -  X={monitor.position_x}, Y={monitor.position_y}",
                row=row + 1, column=col,
                thumbnail_png=thumb,
            )
            self._cards.append(card)

        for c in range(cols):
            outer.grid_columnconfigure(c, weight=1, uniform="cols")

        self._cards[0].focus_set()
        self.window.bind("<Escape>", lambda event: self._on_cancel())

    def _calculate_height(self, count: int, cols: int) -> int:
        rows = (count + 1 + cols - 1) // cols
        return self.CARD_PAD * 2 + 32 + rows * (self.CARD_HEIGHT + self.CARD_PAD)

    def _build_card(self, parent: tk.Widget, callback: Callable[[], None], *, title: str,
                    subtitle: str, detail: str, row: int, column: int,
                    accent: bool = False,
                    thumbnail_png: Optional[bytes] = None) -> tk.Frame:
        border_colour = Palette.BG_BORDER if accent else "#30363d"
        frame = tk.Frame(parent, bg=border_colour, padx=1, pady=1)
        frame.grid(row=row, column=column, padx=(0, self.CARD_PAD) if column == 0 else (0, 0),
                   pady=(0, self.CARD_PAD), sticky="nsew")

        inner = tk.Frame(frame, bg=Palette.BG, padx=14, pady=12)
        inner.pack(fill=tk.BOTH, expand=True)

        title_label = tk.Label(
            inner, text=title, bg=Palette.BG,
            fg=Palette.BG_BORDER if accent else Palette.FG_TIME,
            font=("Segoe UI", 12, "bold"), anchor="w",
        )
        title_label.pack(fill=tk.X)

        thumb_label = self._build_thumbnail_label(inner, thumbnail_png)
        if thumb_label is not None:
            thumb_label.pack(fill=tk.X, pady=(8, 0))

        subtitle_label = tk.Label(
            inner, text=subtitle, bg=Palette.BG, fg=Palette.FG_TIME,
            font=("Segoe UI", 10), anchor="w", wraplength=self.CARD_WIDTH - 28,
        )
        subtitle_label.pack(fill=tk.X, pady=(8, 0))

        detail_label = tk.Label(
            inner, text=detail, bg=Palette.BG, fg="#8b949e",
            font=("Segoe UI", 9), anchor="w", wraplength=self.CARD_WIDTH - 28,
        )
        detail_label.pack(fill=tk.X, pady=(4, 0))

        clickable = [frame, inner, title_label, subtitle_label, detail_label]
        if thumb_label is not None:
            clickable.append(thumb_label)

        for widget in clickable:
            widget.bind("<Button-1>", lambda event, cb=callback: cb())
            widget.configure(cursor="hand2")

        return frame

    def _build_thumbnail_label(self, parent: tk.Widget, png_bytes: Optional[bytes]) -> Optional[tk.Label]:
        if png_bytes is None:
            return None
        try:
            image = tk.PhotoImage(data=png_bytes)
        except tk.TclError:
            return None
        self._image_refs.append(image)
        label = tk.Label(parent, image=image, bg=Palette.BG, bd=0)
        return label

    def _submit(self, selection: MonitorSelection) -> None:
        if self._closed:
            return
        self._closed = True
        self.result = selection
        # Disable all cards to prevent double submission.
        for card in self._cards:
            try:
                card.configure(cursor="arrow")
            except tk.TclError:
                pass
        self.window.destroy()

    def _on_cancel(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.result = None
        self.window.destroy()

    def show(self) -> Optional[MonitorSelection]:
        self.window.wait_window()
        return self.result


# ---------------------------------------------------------------------------
# Recording overlay (relocated from main.py)
# ---------------------------------------------------------------------------

class RecordingIndicator:
    """A small, always-on-top, draggable overlay that shows REC + elapsed time + Stop.

    The overlay is implemented as a :class:`tk.Toplevel` parented to the
    application's persistent root (the same one that owns the message queue).
    This keeps a single Tk event loop alive so the AppController can keep
    processing background messages (e.g. ``StopProgressMsg`` and
    ``StopCompleteMsg``) while the overlay is shown.
    """

    def __init__(self, parent: tk.Misc, *, stop_fn: Callable[[], None],
                 check_fn: Optional[Callable[[], bool]] = None,
                 crash_fn: Optional[Callable[[], None]] = None,
                 stopping_overlay_factory: Optional[Callable[[], "StoppingOverlay"]] = None):
        self.parent = parent
        self.stop_fn = stop_fn
        self.check_fn = check_fn
        self.crash_fn = crash_fn
        self.stopping_overlay_factory = stopping_overlay_factory
        self.start_time = time.time()
        self.running = True
        self.pulse_on = True
        self._drag_x = 0
        self._drag_y = 0
        self._stopping_overlay: Optional["StoppingOverlay"] = None
        self._stop_requested = False

        self.window = tk.Toplevel(parent)
        self.window.title("Recording")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.92)
        self.window.configure(bg=Palette.BG_BORDER)

        win_w, win_h = 230, 50
        screen_w = self.window.winfo_screenwidth()
        self.window.geometry(f"{win_w}x{win_h}+{screen_w - win_w - 24}+18")

        inner = tk.Frame(self.window, bg=Palette.BG, padx=10, pady=6)
        inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        left = tk.Frame(inner, bg=Palette.BG)
        left.pack(side=tk.LEFT)

        self.dot_label = tk.Label(
            left, text="\u25cf", fg=Palette.FG_REC, bg=Palette.BG,
            font=("Segoe UI", 14),
        )
        self.dot_label.pack(side=tk.LEFT)

        self.rec_label = tk.Label(
            left, text="REC", fg=Palette.FG_REC, bg=Palette.BG,
            font=("Segoe UI", 10, "bold"),
        )
        self.rec_label.pack(side=tk.LEFT, padx=(2, 0))

        self.time_label = tk.Label(
            inner, text="00:00:00", fg=Palette.FG_TIME, bg=Palette.BG,
            font=("Consolas", 11),
        )
        self.time_label.pack(side=tk.LEFT, padx=(12, 0))

        self.stop_btn = tk.Button(
            inner, text=" \u25a0 ", fg=Palette.BTN_FG, bg=Palette.BTN_BG,
            activebackground="#c1121f", activeforeground="white",
            font=("Segoe UI", 9, "bold"), bd=0, padx=6, pady=0,
            cursor="hand2", command=self._on_stop,
        )
        self.stop_btn.pack(side=tk.RIGHT)

        for widget in (inner, self.dot_label, self.rec_label, self.time_label):
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)

        # Schedule UI ticks via the parent so they run in the same event loop
        # as the AppController's _drain_queue.
        self._schedule_tick_timer()
        self._schedule_tick_pulse()
        self._schedule_tick_health_check()

        self.window.protocol("WM_DELETE_WINDOW", self._on_stop)

    # Backwards-compatible alias for code that still references ``self.root``.
    @property
    def root(self) -> tk.Misc:
        return self.window

    def _start_drag(self, event):
        self._drag_x = event.x_root - self.window.winfo_x()
        self._drag_y = event.y_root - self.window.winfo_y()

    def _on_drag(self, event):
        self.window.geometry(f"+{event.x_root - self._drag_x}+{event.y_root - self._drag_y}")

    def _schedule_tick_timer(self):
        if not self.running:
            return
        try:
            elapsed = int(time.time() - self.start_time)
            h, m, s = elapsed // 3600, (elapsed % 3600) // 60, elapsed % 60
            self.time_label.config(text=f"{h:02d}:{m:02d}:{s:02d}")
            self.window.after(500, self._schedule_tick_timer)
        except tk.TclError:
            return

    def _schedule_tick_pulse(self):
        if not self.running:
            return
        try:
            self.pulse_on = not self.pulse_on
            colour = Palette.FG_REC if self.pulse_on else Palette.FG_REC_DIM
            self.dot_label.config(fg=colour)
            self.window.after(700, self._schedule_tick_pulse)
        except tk.TclError:
            return

    def _schedule_tick_health_check(self):
        """Destroy the overlay if OBS exits on its own (e.g. crash)."""
        if not self.running:
            return
        # If the user has already initiated a stop, do not interfere: the
        # StoppingOverlay is shown by the controller and it owns the shutdown.
        if self._stopping_overlay is not None:
            try:
                self.window.after(1000, self._schedule_tick_health_check)
            except tk.TclError:
                return
            return
        try:
            still_alive = bool(self.check_fn and self.check_fn())
        except Exception:
            still_alive = False
        if not still_alive:
            self.running = False
            try:
                self.window.destroy()
            except tk.TclError:
                pass
            # Notify the controller so it can clean up OBS and quit the app.
            if self.crash_fn is not None:
                try:
                    self.crash_fn()
                except Exception:
                    pass
            return
        try:
            self.window.after(1000, self._schedule_tick_health_check)
        except tk.TclError:
            return

    def _on_stop(self):
        if self._stop_requested or not self.running:
            return
        self._stop_requested = True
        self.running = False
        self.stop_btn.config(state=tk.DISABLED, text=" ... ")
        # Show the stopping overlay (parented to the controller root so it
        # survives this overlay being destroyed once cleanup finishes).
        if self.stopping_overlay_factory is not None:
            try:
                self._stopping_overlay = self.stopping_overlay_factory()
            except Exception:
                self._stopping_overlay = None
        # ``stop_fn`` is responsible for notifying the controller (e.g. via
        # the message queue) so the UI thread can drive the actual teardown.
        try:
            self.stop_fn()
        except Exception:
            pass

    def destroy(self) -> None:
        """Called by the controller once OBS has been fully torn down."""
        self.running = False
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    @property
    def elapsed_seconds(self) -> int:
        return int(time.time() - self.start_time)
