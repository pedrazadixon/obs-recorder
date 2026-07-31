"""Smoke tests for the thumbnail capture module."""

from __future__ import annotations

import io
import sys
import unittest

from PIL import Image

from obs_recorder import thumbnails
from obs_recorder.models import MonitorInfo


def _is_mostly_black(png_bytes: bytes, threshold: float = 0.95) -> bool:
    """Return True if at least ``threshold`` fraction of pixels are black."""
    image = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    pixels = list(image.getdata())
    if not pixels:
        return True
    total = len(pixels)
    black = sum(1 for r, g, b in pixels if r < 5 and g < 5 and b < 5)
    return (black / total) >= threshold


class CaptureTests(unittest.TestCase):
    def test_capture_monitor_returns_png(self):
        if sys.platform != "win32":
            self.skipTest("Only Windows supports ImageGrab here.")
        monitor = MonitorInfo(
            index=0, name="Primary", monitor_id="0",
            position_x=0, position_y=0, width=320, height=240,
        )
        png = thumbnails.capture_monitor(monitor)
        self.assertIsNotNone(png)
        self.assertGreater(len(png or b""), 0)
        self.assertTrue((png or b"").startswith(b"\x89PNG"))

    def test_capture_all_returns_png(self):
        if sys.platform != "win32":
            self.skipTest("Only Windows supports ImageGrab here.")
        monitors = [
            MonitorInfo(index=0, name="A", monitor_id="0",
                        position_x=0, position_y=0, width=320, height=240),
            MonitorInfo(index=1, name="B", monitor_id="1",
                        position_x=320, position_y=0, width=320, height=240),
        ]
        png = thumbnails.capture_all(monitors)
        self.assertIsNotNone(png)
        self.assertTrue((png or b"").startswith(b"\x89PNG"))

    def test_capture_all_monitors_returns_dict(self):
        if sys.platform != "win32":
            self.skipTest("Only Windows supports ImageGrab here.")
        monitors = [
            MonitorInfo(index=0, name="Primary", monitor_id="0",
                        position_x=0, position_y=0, width=320, height=240),
            MonitorInfo(index=1, name="Secondary", monitor_id="1",
                        position_x=1920, position_y=0, width=320, height=240),
        ]
        result, all_thumb = thumbnails.capture_all_monitors(monitors)
        self.assertIsInstance(result, dict)
        # The primary monitor should always produce a valid thumbnail.
        self.assertIn(0, result)


if __name__ == "__main__":
    unittest.main()
