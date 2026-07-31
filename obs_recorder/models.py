"""Typed models used across the application."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class RecordingState(str, Enum):
    """Represents the OBS recording state discovered at startup."""

    NOT_RUNNING = "not_running"          # No OBS process detected.
    RUNNING_IDLE = "running_idle"        # OBS is open but not recording.
    RUNNING_RECORDING = "running_recording"  # OBS is open and recording.
    UNKNOWN = "unknown"                  # Process detected but state unknown.


@dataclass(frozen=True)
class MonitorInfo:
    """A monitor resolved from OBS ``GetMonitorList`` and ``monitor_capture``."""

    index: int
    name: str
    monitor_id: str
    position_x: int
    position_y: int
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"Monitor {self.index + 1}  -  {self.name}"

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"


@dataclass(frozen=True)
class MonitorSelection:
    """Represents a user choice in the picker."""

    kind: str                       # "all" or "single"
    monitor_index: Optional[int] = None  # Meaningful only when kind == "single".
    monitor_id: Optional[str] = None

    @property
    def is_all(self) -> bool:
        return self.kind == "all"


@dataclass
class SessionState:
    """Live state of the OBS session used by the controller."""

    obs_process: Optional[object] = None      # subprocess.Popen (typed late to avoid cycles).
    client: Optional[object] = None           # obsws.ReqClient.
    monitors: list[MonitorInfo] = field(default_factory=list)
    mic_devices: list = field(default_factory=list)
    output_devices: list = field(default_factory=list)
    canvas_width: int = 0
    canvas_height: int = 0
    min_x: int = 0
    min_y: int = 0
    is_recording: bool = False
