"""Unit tests for the OBS service module.

These tests do not require a running OBS instance. They cover geometry,
canvas calculation, and high-level behaviours that can be exercised with
plain dataclasses.
"""

from __future__ import annotations

import unittest

from obs_recorder import obs_service
from obs_recorder.models import MonitorInfo


class GeometryParsingTests(unittest.TestCase):
    def test_parses_basic_geometry(self):
        self.assertEqual(
            obs_service._parse_capture_geometry("LG ULTRAGEAR: 1920x1080 @ 1920,0"),
            (1920, 0, 1920, 1080),
        )

    def test_parses_primary_suffix(self):
        self.assertEqual(
            obs_service._parse_capture_geometry("LG ULTRAGEAR: 1920x1080 @ 0,0 (Primary Monitor)"),
            (0, 0, 1920, 1080),
        )

    def test_parses_negative_position(self):
        self.assertEqual(
            obs_service._parse_capture_geometry("Dell: 2560x1440 @ -2560,-120"),
            (-2560, -120, 2560, 1440),
        )

    def test_returns_none_without_geometry(self):
        self.assertIsNone(obs_service._parse_capture_geometry("Display 1"))
        self.assertIsNone(obs_service._parse_capture_geometry(""))


class _FakeClient:
    """Minimal OBS client for exercising :func:`resolve_monitors`.

    ``monitor_list`` are the GetMonitorList entries (geometry/thumbnails);
    ``capture_items`` are the monitor_capture ``monitor_id`` property items
    (recording). Their order is intentionally independent so tests can model
    the real-world case where OBS enumerates them differently.
    """

    def __init__(self, monitor_list, capture_items):
        self._monitor_list = monitor_list
        self._capture_items = capture_items

    def get_monitor_list(self):
        return {"monitors": self._monitor_list}

    def create_input(self, *args, **kwargs):
        return None

    def remove_input(self, *args, **kwargs):
        return None

    def get_input_properties_list_property_items(self, input_name, property_name):
        return {"property_items": self._capture_items}


def _mon(x, y, w=1920, h=1080, name="Display"):
    return {"monitorName": name, "monitorPositionX": x, "monitorPositionY": y,
            "monitorWidth": w, "monitorHeight": h}


def _cap(item_name, monitor_id):
    return {"itemName": item_name, "itemValue": monitor_id}


class ResolveMonitorsTests(unittest.TestCase):
    def test_pairs_by_geometry_when_lists_are_swapped(self):
        # GetMonitorList: [0]@0,0  [1]@1920,0   (the on-screen numbering)
        monitor_list = [_mon(0, 0), _mon(1920, 0)]
        # monitor_capture enumerates them in the OPPOSITE order (the bug).
        capture_items = [
            _cap("LG: 1920x1080 @ 1920,0", "ID_RIGHT"),
            _cap("LG: 1920x1080 @ 0,0 (Primary Monitor)", "ID_LEFT"),
        ]
        monitors = obs_service.resolve_monitors(_FakeClient(monitor_list, capture_items), "S")

        # Monitor 1 lives at 0,0 and MUST carry the id whose name says @0,0.
        self.assertEqual((monitors[0].position_x, monitors[0].position_y), (0, 0))
        self.assertEqual(monitors[0].monitor_id, "ID_LEFT")
        # Monitor 2 lives at 1920,0 and MUST carry the @1920,0 id.
        self.assertEqual((monitors[1].position_x, monitors[1].position_y), (1920, 0))
        self.assertEqual(monitors[1].monitor_id, "ID_RIGHT")

    def test_three_monitors_scrambled_order(self):
        monitor_list = [_mon(0, 0), _mon(1920, 0), _mon(-1920, 0)]
        capture_items = [
            _cap("A: 1920x1080 @ -1920,0", "ID_A"),
            _cap("B: 1920x1080 @ 0,0", "ID_B"),
            _cap("C: 1920x1080 @ 1920,0", "ID_C"),
        ]
        monitors = obs_service.resolve_monitors(_FakeClient(monitor_list, capture_items), "S")
        by_pos = {m.position_x: m.monitor_id for m in monitors}
        self.assertEqual(by_pos, {0: "ID_B", 1920: "ID_C", -1920: "ID_A"})

    def test_same_resolution_disambiguated_by_position(self):
        monitor_list = [_mon(0, 0), _mon(0, 1080)]  # stacked, identical size
        capture_items = [
            _cap("Top: 1920x1080 @ 0,0", "ID_TOP"),
            _cap("Bottom: 1920x1080 @ 0,1080", "ID_BOTTOM"),
        ]
        monitors = obs_service.resolve_monitors(_FakeClient(monitor_list, capture_items), "S")
        self.assertEqual(monitors[0].monitor_id, "ID_TOP")
        self.assertEqual(monitors[1].monitor_id, "ID_BOTTOM")

    def test_falls_back_to_index_without_geometry(self):
        monitor_list = [_mon(0, 0), _mon(1920, 0)]
        capture_items = [_cap("Display 1", "ID_0"), _cap("Display 2", "ID_1")]
        monitors = obs_service.resolve_monitors(_FakeClient(monitor_list, capture_items), "S")
        # No geometry to match on -> positional fallback (no worse than before).
        self.assertEqual(monitors[0].monitor_id, "ID_0")
        self.assertEqual(monitors[1].monitor_id, "ID_1")


class CanvasCalculationTests(unittest.TestCase):
    def test_single_monitor(self):
        monitors = [
            MonitorInfo(index=0, name="Primary", monitor_id="0",
                        position_x=0, position_y=0, width=1920, height=1080),
        ]
        min_x, min_y, canvas_w, canvas_h = obs_service.calculate_canvas_for_monitors(monitors)
        self.assertEqual(min_x, 0)
        self.assertEqual(min_y, 0)
        self.assertEqual(canvas_w, 1920)
        self.assertEqual(canvas_h, 1080)

    def test_multi_monitor_with_negative_origin(self):
        monitors = [
            MonitorInfo(index=0, name="Left", monitor_id="0",
                        position_x=-1920, position_y=0, width=1920, height=1080),
            MonitorInfo(index=1, name="Right", monitor_id="1",
                        position_x=0, position_y=0, width=1920, height=1080),
        ]
        min_x, min_y, canvas_w, canvas_h = obs_service.calculate_canvas_for_monitors(monitors)
        self.assertEqual(min_x, -1920)
        self.assertEqual(min_y, 0)
        self.assertEqual(canvas_w, 3840)
        self.assertEqual(canvas_h, 1080)

    def test_empty_raises(self):
        with self.assertRaises(RuntimeError):
            obs_service.calculate_canvas_for_monitors([])


if __name__ == "__main__":
    unittest.main()
