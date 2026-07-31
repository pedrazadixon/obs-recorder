"""Capture small thumbnails of each monitor for the picker dialog.

Strategy
--------
``PIL.ImageGrab.grab(bbox=...)`` returns a black image for monitors other
than the primary one because it does not convert virtual-screen coordinates
correctly when ``all_screens`` is left at its default ``False``. To work
around this we:

1. Make the process per-monitor DPI aware so coordinate spaces are
   consistent.
2. Capture the full virtual desktop once via ``all_screens=True``.
3. Crop each monitor thumbnail from that single capture using the
   virtual-desktop origin reported by ``GetSystemMetrics``.
"""

from __future__ import annotations

import ctypes
import io
import sys
from typing import Optional

from PIL import Image, ImageGrab

from .models import MonitorInfo


# Tuned for the picker card size.
THUMB_MAX_WIDTH = 220
THUMB_MAX_HEIGHT = 110


_DPI_AWARENESS_DONE = False


def _ensure_dpi_awareness() -> None:
    """Make the process DPI aware so coordinate spaces match between OBS and PIL."""
    global _DPI_AWARENESS_DONE
    if _DPI_AWARENESS_DONE:
        return
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        if hasattr(user32, "SetThreadDpiAwarenessContext"):
            # PER_MONITOR_AWARE_V2 = -4
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        elif hasattr(user32, "SetProcessDpiAwareness"):
            user32.SetProcessDpiAwareness(2)
        elif hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware()
    except Exception:
        pass
    _DPI_AWARENESS_DONE = True


def _virtual_desktop_origin() -> tuple[int, int]:
    """Return the (x, y) origin of the virtual desktop in physical pixels."""
    if sys.platform != "win32":
        return 0, 0
    try:
        user32 = ctypes.windll.user32
        return int(user32.GetSystemMetrics(76)), int(user32.GetSystemMetrics(77))
    except Exception:
        return 0, 0


def _resize_to_fit(width: int, height: int) -> tuple[int, int]:
    """Return a box that keeps the aspect ratio inside ``THUMB_MAX_WIDTH/HEIGHT``."""
    if width <= 0 or height <= 0:
        return THUMB_MAX_WIDTH, THUMB_MAX_HEIGHT
    scale = min(THUMB_MAX_WIDTH / width, THUMB_MAX_HEIGHT / height)
    return max(1, int(width * scale)), max(1, int(height * scale))


def _capture_virtual_desktop() -> Optional[Image.Image]:
    """Capture the full Windows virtual desktop as a single ``PIL.Image``."""
    if sys.platform != "win32":
        return None
    _ensure_dpi_awareness()
    try:
        return ImageGrab.grab(all_screens=True)
    except Exception:
        return None


def _crop_and_encode(image: Optional[Image.Image], bbox: tuple[int, int, int, int]) -> Optional[bytes]:
    if image is None:
        return None

    origin_x, origin_y = _virtual_desktop_origin()
    left, top, right, bottom = bbox

    # Translate from virtual-desktop coordinates to image-local coordinates.
    crop_box = (left - origin_x, top - origin_y, right - origin_x, bottom - origin_y)

    # Clamp to the image bounds to avoid empty/black crops.
    img_w, img_h = image.size
    crop_box = (
        max(0, min(crop_box[0], img_w)),
        max(0, min(crop_box[1], img_h)),
        max(0, min(crop_box[2], img_w)),
        max(0, min(crop_box[3], img_h)),
    )

    if crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
        return None

    try:
        cropped = image.crop(crop_box)
    except Exception:
        return None

    if cropped.width <= 0 or cropped.height <= 0:
        return None

    new_w, new_h = _resize_to_fit(cropped.width, cropped.height)
    resized = cropped.resize((new_w, new_h), Image.BILINEAR)

    buffer = io.BytesIO()
    try:
        resized.save(buffer, format="PNG", optimize=True)
    except Exception:
        return None
    return buffer.getvalue()


def capture_monitor(monitor: MonitorInfo, *, desktop: Optional[Image.Image] = None) -> Optional[bytes]:
    """Capture a monitor thumbnail and return PNG bytes for ``PhotoImage``."""
    bbox = (
        monitor.position_x,
        monitor.position_y,
        monitor.position_x + monitor.width,
        monitor.position_y + monitor.height,
    )
    if desktop is None:
        desktop = _capture_virtual_desktop()
    return _crop_and_encode(desktop, bbox)


def capture_all(monitors: list[MonitorInfo], *, desktop: Optional[Image.Image] = None) -> Optional[bytes]:
    """Capture a thumbnail that includes every monitor (best-effort)."""
    if not monitors:
        return None
    bbox = (
        min(m.position_x for m in monitors),
        min(m.position_y for m in monitors),
        max(m.position_x + m.width for m in monitors),
        max(m.position_y + m.height for m in monitors),
    )
    if desktop is None:
        desktop = _capture_virtual_desktop()
    return _crop_and_encode(desktop, bbox)


def capture_all_monitors(monitors: list[MonitorInfo]) -> tuple[dict[int, bytes], Optional[bytes]]:
    """Capture every monitor and the "all screens" thumbnail in a single pass."""
    if sys.platform != "win32" or not monitors:
        return {}, None
    desktop = _capture_virtual_desktop()
    thumbnails: dict[int, bytes] = {}
    for monitor in monitors:
        png = capture_monitor(monitor, desktop=desktop)
        if png is not None:
            thumbnails[monitor.index] = png
    all_thumb = capture_all(monitors, desktop=desktop)
    return thumbnails, all_thumb
