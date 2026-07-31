"""obs-recorder package.

Modules:
    models: Typed dataclasses for monitors, selection and session state.
    obs_service: Process management, WebSocket, scene/canvas/sources setup.
    ui: Tkinter views (dialog, loading, monitor picker, recording overlay).
    app: Application controller that wires UI and OBS service together.
"""

from .models import MonitorInfo, MonitorSelection, SessionState

__all__ = ["MonitorInfo", "MonitorSelection", "SessionState"]
