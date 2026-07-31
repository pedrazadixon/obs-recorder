"""OBS process and WebSocket service.

This module encapsulates:

- Detection of an already-running OBS (with recording state).
- Launching a portable OBS instance.
- Waiting for the WebSocket API to be ready.
- Profile / scene collection / scene / canvas / source configuration.
- Clean shutdown of OBS (recording + process + sentinel folder).
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

# Suppress noisy OBS SDK traceback logging for expected errors.
logging.getLogger("obsws_python").setLevel(logging.CRITICAL)

import obsws_python as obsws  # noqa: E402

from .models import MonitorInfo, RecordingState


# ---------------------------------------------------------------------------
# Constants (mirrored from the original main.py)
# ---------------------------------------------------------------------------

OBS_DIR = Path(__file__).resolve().parent.parent / "OBS-Studio" / "bin" / "64bit"
OBS_EXE = OBS_DIR / "obs64.exe"

OBS_HOST = "127.0.0.1"
OBS_PORT = 4455
OBS_PASSWORD = "123456"

PROFILE_NAME = "_Auto Recording"
SCENE_COLLECTION_NAME = "_Auto Recording"
SCENE_NAME = "_Auto Recording"

FPS = 24

RESET_SCENE_EACH_RUN = True

SENTINEL_PATH = Path(__file__).resolve().parent.parent / "OBS-Studio" / "config" / "obs-studio" / ".sentinel"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _val(obj, *keys):
    """Return the first truthy value found by trying dict-key access then getattr."""
    for k in keys:
        if isinstance(obj, dict):
            v = obj.get(k)
        else:
            v = getattr(obj, k, None)
        if v is not None:
            return v
    return None


def get_item_name(item) -> str:
    return str(_val(item, "item_name", "itemName", "name") or _val(item, "item_value", "itemValue") or "")


def get_item_value(item):
    return _val(item, "item_value", "itemValue", "value")


def sanitize_obs_name(name: str) -> str:
    name = re.sub(r"\s+", " ", name)
    name = re.sub(r'[<>:"/\\|?*]', "-", name)
    return name.strip()


# ---------------------------------------------------------------------------
# Existing OBS detection
# ---------------------------------------------------------------------------

def is_obs_process_running() -> bool:
    """Return True if ``obs64.exe`` is present on Windows."""
    if sys.platform != "win32":  # type: ignore[unreachable]
        return False
    try:
        output = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq obs64.exe"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=0x08000000,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return False
    return "obs64.exe" in (output.stdout or "")


def _detect_obs_ws_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    """Return True if a TCP connection to the OBS WebSocket port succeeds."""
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def detect_obs_state(host: str = OBS_HOST, port: int = OBS_PORT, password: str = OBS_PASSWORD) -> RecordingState:
    """Detect whether OBS is running and, if accessible, whether it is recording."""
    if not is_obs_process_running() and not _detect_obs_ws_port_open(host, port):
        return RecordingState.NOT_RUNNING

    # Try to obtain a quick state via WebSocket.
    try:
        client = obsws.ReqClient(host=host, port=port, password=password, timeout=3)
    except Exception:
        return RecordingState.UNKNOWN

    try:
        status = client.get_record_status()
        is_recording = bool(_val(status, "output_active", "outputActive") or False)
        return RecordingState.RUNNING_RECORDING if is_recording else RecordingState.RUNNING_IDLE
    except Exception:
        return RecordingState.UNKNOWN
    finally:
        try:
            client.disconnect()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# OBS launch / wait
# ---------------------------------------------------------------------------

def start_obs(args: Optional[list[str]] = None, detached: bool = False) -> subprocess.Popen:
    args = args or []
    print(f"Starting OBS at: {OBS_EXE}")
    print(f"Arguments: {' '.join(args)}")

    # CREATE_NO_WINDOW (0x08000000) prevents the child process from creating
    # a console window when launched from a GUI app (e.g. a Nuitka-built
    # windowless executable). subprocess.DETACHED_PROCESS already detaches
    # the process, but it does NOT hide the console on its own; combining
    # the two flags gives a clean, console-less launch in both modes.
    CREATE_NO_WINDOW = 0x08000000
    creationflags = CREATE_NO_WINDOW
    if detached:
        creationflags |= subprocess.DETACHED_PROCESS

    return subprocess.Popen(
        [str(OBS_EXE), *args],
        cwd=str(OBS_DIR),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def wait_for_obs(host: str, port: int, password: str, max_retries: int = 20, delay: float = 1.0,
                 on_progress: Optional[Callable[[int, int], None]] = None,
                 timeout: int = 10) -> obsws.ReqClient:
    for attempt in range(1, max_retries + 1):
        try:
            if on_progress:
                on_progress(attempt, max_retries)
            print(f"Trying to connect to OBS WebSocket (attempt {attempt}/{max_retries})...")
            client = obsws.ReqClient(host=host, port=port, password=password, timeout=timeout)
            client.get_profile_list()  # Smoke test.
            print("Connected to OBS WebSocket successfully and OBS is ready.")
            return client
        except Exception as err:
            print(f"OBS is not ready yet ({err}). Waiting...")
            if attempt == max_retries:
                raise RuntimeError(f"Could not connect to OBS WebSocket after {max_retries} attempts.") from err
            time.sleep(delay)


# ---------------------------------------------------------------------------
# Profile / collection / scene
# ---------------------------------------------------------------------------

def ensure_profile(client: obsws.ReqClient, profile_name: str):
    profile_list = client.get_profile_list()
    profiles = _val(profile_list, "profiles") or []
    current = _val(profile_list, "current_profile_name", "currentProfileName") or ""

    if profile_name not in profiles:
        client.create_profile(profile_name)
        print(f'Profile created: "{profile_name}"')
        print(f'Active profile: "{profile_name}"')
        return

    print(f'Profile already exists: "{profile_name}"')

    if current != profile_name:
        client.set_current_profile(profile_name)

    print(f'Active profile: "{profile_name}"')


def ensure_scene_collection(client: obsws.ReqClient, collection_name: str):
    collection_list = client.get_scene_collection_list()
    collections = _val(collection_list, "scene_collections", "sceneCollections") or []
    current = _val(collection_list, "current_scene_collection_name", "currentSceneCollectionName") or ""

    if collection_name not in collections:
        client.create_scene_collection(collection_name)
        print(f'Collection created: "{collection_name}"')
        print(f'Active collection: "{collection_name}"')
        return

    print(f'Collection already exists: "{collection_name}"')

    if current != collection_name:
        client.set_current_scene_collection(collection_name)

    print(f'Active collection: "{collection_name}"')


def _select_other_scene(client: obsws.ReqClient, scene_name: str) -> None:
    """Switch the current program scene to something other than ``scene_name``.

    Required to avoid a hang in ``obsws-python`` 1.8.0 when removing the
    active scene: ``ObsClient.req`` does a single blocking ``recv()`` and
    OBS-WS v5 may delay or mix the response with events, leaving the call
    waiting forever. See the project notes for the upstream issue.
    """
    scene_list = client.get_scene_list()
    scenes = _val(scene_list, "scenes") or []

    # Pick any existing scene that is not the target.
    for s in scenes:
        existing = _val(s, "scene_name", "sceneName")
        if existing and existing != scene_name:
            client.set_current_program_scene(existing)
            return

    # No other scene available: create a temporary one and switch to it.
    temp_name = f"_Temp_{int(time.time())}"
    try:
        client.create_scene(temp_name)
        client.set_current_program_scene(temp_name)
    except Exception:
        pass


def ensure_scene(client: obsws.ReqClient, scene_name: str, reset: bool = False):
    scene_list = client.get_scene_list()
    scenes = _val(scene_list, "scenes") or []
    exists = any(_val(s, "scene_name", "sceneName") == scene_name for s in scenes)

    if exists and reset:
        # ``obsws-python`` 1.8.0 hangs on ``remove_scene`` when the scene is
        # the current program scene (recv() blocks without timeout). Switch
        # to a different scene first.
        _select_other_scene(client, scene_name)
        client.remove_scene(scene_name)
        client.create_scene(scene_name)
        print(f'Scene recreated: "{scene_name}"')
    elif not exists:
        client.create_scene(scene_name)
        print(f'Scene created: "{scene_name}"')
    else:
        print(f'Scene already exists: "{scene_name}"')

    client.set_current_program_scene(scene_name)


# ---------------------------------------------------------------------------
# Device discovery (temp inputs)
# ---------------------------------------------------------------------------

def create_temp_input(client: obsws.ReqClient, scene_name: str, input_name: str, input_kind: str):
    remove_input_if_exists(client, input_name)
    try:
        client.create_input(scene_name, input_name, input_kind, {}, False)
    except Exception as err:
        print(f'Could not create temporary input "{input_name}": {err}')


def get_property_items(client: obsws.ReqClient, input_name: str, property_name: str) -> list:
    result = client.get_input_properties_list_property_items(input_name, property_name)
    return _val(result, "property_items", "propertyItems") or []


def remove_input_if_exists(client: obsws.ReqClient, input_name: str):
    try:
        client.remove_input(input_name)
    except Exception:
        pass


def discover_microphones(client: obsws.ReqClient, scene_name: str) -> list:
    temp = "_Temp Mic Discovery"
    create_temp_input(client, scene_name, temp, "wasapi_input_capture")
    devices = get_property_items(client, temp, "device_id")
    remove_input_if_exists(client, temp)
    return devices


def discover_audio_outputs(client: obsws.ReqClient, scene_name: str) -> list:
    temp = "_Temp Output Discovery"
    create_temp_input(client, scene_name, temp, "wasapi_output_capture")
    devices = get_property_items(client, temp, "device_id")
    remove_input_if_exists(client, temp)
    return devices


def discover_monitor_inputs(client: obsws.ReqClient, scene_name: str) -> list:
    temp = "_Temp Monitor Discovery"
    create_temp_input(client, scene_name, temp, "monitor_capture")
    monitors = get_property_items(client, temp, "monitor_id")
    remove_input_if_exists(client, temp)
    return [m for m in monitors if get_item_value(m) != "DUMMY"]


# ---------------------------------------------------------------------------
# Resolution of monitors (correlate GetMonitorList with monitor_capture)
# ---------------------------------------------------------------------------

_CAPTURE_GEOMETRY_RE = re.compile(r"(\d+)\s*x\s*(\d+)\s*@\s*(-?\d+)\s*,\s*(-?\d+)")


def _parse_capture_geometry(item_name: str) -> Optional[tuple[int, int, int, int]]:
    """Extract ``(x, y, width, height)`` from a ``monitor_capture`` item name.

    OBS names each ``monitor_id`` property item like
    ``"LG ULTRAGEAR: 1920x1080 @ 1920,0"`` (optionally with a
    ``" (Primary Monitor)"`` suffix). The embedded geometry lets us pair the
    capture id with the matching ``GetMonitorList`` entry instead of trusting
    that both lists happen to enumerate monitors in the same order (they do
    not: OBS enumerates ``monitor_capture`` ids by GPU/adapter, which can be a
    different order than ``EnumDisplayMonitors``). Returns ``None`` if the name
    does not embed geometry.
    """
    match = _CAPTURE_GEOMETRY_RE.search(item_name or "")
    if not match:
        return None
    width, height, x, y = (int(g) for g in match.groups())
    return x, y, width, height


def _match_capture_index(captures: list[dict], used: set[int],
                         px: int, py: int, pw: int, ph: int) -> Optional[int]:
    """Return the index of the unused capture item matching a monitor's geometry.

    Prefers an exact position + size match, then a position-only match. Capture
    items whose name did not embed geometry are skipped (``geo is None``).
    """
    for wanted_size in (True, False):
        for idx, cap in enumerate(captures):
            if idx in used or cap["geo"] is None:
                continue
            cx, cy, cw, ch = cap["geo"]
            if cx == px and cy == py and (not wanted_size or (cw == pw and ch == ph)):
                return idx
    return None


def resolve_monitors(client: obsws.ReqClient, scene_name: str) -> list[MonitorInfo]:
    """Return correlated :class:`MonitorInfo` records.

    Correlates ``get_monitor_list`` (real Windows display topology, used for
    geometry and thumbnails) with the ``monitor_id`` values exposed by
    ``monitor_capture`` (used to actually record). The two lists are **not**
    guaranteed to enumerate monitors in the same order, so we pair them by the
    geometry embedded in each ``monitor_capture`` item name rather than by
    index. This ensures the monitor the user picks (its thumbnail/position) is
    the monitor whose ``monitor_id`` gets recorded.
    """
    monitor_list_result = client.get_monitor_list()
    monitor_list = _val(monitor_list_result, "monitors") or []
    if not monitor_list:
        raise RuntimeError("OBS did not return any monitors from GetMonitorList.")

    monitor_items = discover_monitor_inputs(client, scene_name)

    if len(monitor_items) != len(monitor_list):
        # Not fatal: geometry matching can still pair the monitors that do
        # correspond. Only warn so unusual topologies (virtual displays,
        # capture cards) do not abort the whole session.
        print(f"  WARNING: monitor count mismatch (GetMonitorList={len(monitor_list)}, "
              f"monitor_capture={len(monitor_items)}); pairing by geometry.")

    captures = [
        {
            "monitor_id": str(get_item_value(item)),
            "name": get_item_name(item),
            "geo": _parse_capture_geometry(get_item_name(item)),
        }
        for item in monitor_items
    ]

    resolved: list[MonitorInfo] = []
    used: set[int] = set()
    for i, monitor_info in enumerate(monitor_list):
        px = int(_val(monitor_info, "monitor_position_x", "monitorPositionX") or 0)
        py = int(_val(monitor_info, "monitor_position_y", "monitorPositionY") or 0)
        pw = int(_val(monitor_info, "monitor_width", "monitorWidth") or 0)
        ph = int(_val(monitor_info, "monitor_height", "monitorHeight") or 0)
        name = str(_val(monitor_info, "monitor_name", "monitorName") or "")

        match_idx = _match_capture_index(captures, used, px, py, pw, ph)
        if match_idx is None:
            # Fallback: no geometry match (e.g. an OBS build whose item names
            # omit geometry). Pair positionally so behaviour is no worse than
            # before, but flag it because the capture id may be misaligned.
            if i not in used:
                match_idx = i
                print(f"  WARNING: monitor '{name}' matched by index, not geometry "
                      f"(capture id may be misaligned).")
        if match_idx is None:
            raise RuntimeError(f"Could not correlate monitor '{name}' with a monitor_capture id.")

        used.add(match_idx)
        resolved.append(
            MonitorInfo(
                index=i,
                name=name,
                monitor_id=captures[match_idx]["monitor_id"],
                position_x=px,
                position_y=py,
                width=pw,
                height=ph,
            )
        )
    return resolved


# ---------------------------------------------------------------------------
# Canvas / video settings
# ---------------------------------------------------------------------------

def calculate_canvas_for_monitors(monitors: list[MonitorInfo]) -> tuple[int, int, int, int]:
    """Return (min_x, min_y, canvas_width, canvas_height) for the given monitors."""
    if not monitors:
        raise RuntimeError("Cannot calculate canvas from an empty monitor list.")

    min_x = min(m.position_x for m in monitors)
    min_y = min(m.position_y for m in monitors)
    max_x = max(m.position_x + m.width for m in monitors)
    max_y = max(m.position_y + m.height for m in monitors)
    return min_x, min_y, max_x - min_x, max_y - min_y


def apply_video_settings(client: obsws.ReqClient, canvas_width: int, canvas_height: int, fps: int):
    client.set_video_settings(
        numerator=fps,
        denominator=1,
        base_width=canvas_width,
        base_height=canvas_height,
        out_width=canvas_width,
        out_height=canvas_height,
    )
    print(f"Canvas applied to the active profile: {canvas_width}x{canvas_height} @ {fps} FPS")


# ---------------------------------------------------------------------------
# Source creation
# ---------------------------------------------------------------------------

def safe_create_input(client: obsws.ReqClient, scene_name: str, base_name: str, input_kind: str,
                      input_settings: dict) -> str | None:
    input_name = sanitize_obs_name(base_name)
    attempt = 0

    while True:
        try:
            client.create_input(scene_name, input_name, input_kind, input_settings, True)
            print(f"  Added: {input_name}")
            return input_name
        except Exception as err:
            message = str(err)
            if "already exists" in message:
                attempt += 1
                input_name = sanitize_obs_name(f"{base_name} ({attempt})")
                continue
            print(f'  Could not add "{input_name}": {message}')
            return None


def add_microphones(client: obsws.ReqClient, scene_name: str, mic_devices: list):
    print(f"\nMicrophones found: {len(mic_devices)}")
    for mic in mic_devices:
        name = get_item_name(mic)
        value = get_item_value(mic)
        safe_create_input(client, scene_name, f"Mic - {name}", "wasapi_input_capture", {"device_id": value})


def add_audio_outputs(client: obsws.ReqClient, scene_name: str, output_devices: list):
    print(f"\nAudio outputs found: {len(output_devices)}")
    for out in output_devices:
        name = get_item_name(out)
        value = get_item_value(out)
        safe_create_input(client, scene_name, f"Output - {name}", "wasapi_output_capture", {"device_id": value})


def add_monitors(client: obsws.ReqClient, scene_name: str, monitors: list[MonitorInfo],
                 min_x: int, min_y: int):
    """Create a ``monitor_capture`` source for each resolved monitor and position it."""
    print(f"\nMonitors found: {len(monitors)}")

    for monitor in monitors:
        input_name = safe_create_input(
            client,
            scene_name,
            f"Monitor - {monitor.name}",
            "monitor_capture",
            {
                "monitor_id": monitor.monitor_id,
                "capture_cursor": True,
                "method": 2,
            },
        )

        if not input_name:
            continue

        scene_items_result = client.get_scene_item_list(scene_name)
        scene_items = _val(scene_items_result, "scene_items", "sceneItems") or []
        item = next((s for s in scene_items if _val(s, "source_name", "sourceName") == input_name), None)

        if not item:
            print(f'  Could not find sceneItem for "{input_name}".')
            continue

        position_x = monitor.position_x - min_x
        position_y = monitor.position_y - min_y

        item_id = _val(item, "scene_item_id", "sceneItemId")

        client.set_scene_item_transform(scene_name, item_id, {
            "positionX": position_x,
            "positionY": position_y,
            "scaleX": 1,
            "scaleY": 1,
            "boundsType": "OBS_BOUNDS_NONE",
        })

        print(f"  {input_name}: X={position_x}, Y={position_y}, {monitor.width}x{monitor.height}")


def add_specific_monitor(client: obsws.ReqClient, scene_name: str, monitor: MonitorInfo) -> None:
    """Add a single monitor capture positioned at (0,0) of the configured canvas."""
    input_name = safe_create_input(
        client,
        scene_name,
        f"Monitor - {monitor.name}",
        "monitor_capture",
        {
            "monitor_id": monitor.monitor_id,
            "capture_cursor": True,
            "method": 2,
        },
    )
    if not input_name:
        return

    scene_items_result = client.get_scene_item_list(scene_name)
    scene_items = _val(scene_items_result, "scene_items", "sceneItems") or []
    item = next((s for s in scene_items if _val(s, "source_name", "sourceName") == input_name), None)
    if not item:
        print(f'  Could not find sceneItem for "{input_name}".')
        return

    item_id = _val(item, "scene_item_id", "sceneItemId")
    client.set_scene_item_transform(scene_name, item_id, {
        "positionX": 0,
        "positionY": 0,
        "scaleX": 1,
        "scaleY": 1,
        "boundsType": "OBS_BOUNDS_NONE",
    })
    print(f"  {input_name}: X=0, Y=0, {monitor.width}x{monitor.height}")


# ---------------------------------------------------------------------------
# Sentinel folder
# ---------------------------------------------------------------------------

def delete_sentinel() -> None:
    print("Deleting .sentinel folder...")
    try:
        shutil.rmtree(SENTINEL_PATH, ignore_errors=True)
        print(".sentinel folder deleted.")
    except Exception as error:
        print(f"Error deleting .sentinel folder: {error}")


# ---------------------------------------------------------------------------
# Recording lifecycle
# ---------------------------------------------------------------------------

def start_recording(client: obsws.ReqClient) -> bool:
    """Try to start recording via WebSocket and verify the state."""
    try:
        client.start_record()
    except Exception as err:
        print(f"Could not start recording via WebSocket: {err}")
        return False

    time.sleep(0.5)
    try:
        status = client.get_record_status()
        is_recording = bool(_val(status, "output_active", "outputActive") or False)
        if is_recording:
            print("OBS is recording.")
        else:
            print("OBS accepted start_record but is not recording yet.")
        return is_recording
    except Exception:
        return False


def stop_recording_via_ws(client: obsws.ReqClient, settle_seconds: float = 2.0) -> None:
    """Best-effort graceful stop of the recording through the WebSocket."""
    try:
        client.stop_record()
        print("Recording stopped via WebSocket.")
    except Exception as err:
        print(f"Could not stop recording via WebSocket: {err}")
    finally:
        time.sleep(settle_seconds)


def terminate_process(process: Optional[subprocess.Popen], *, timeout: float = 3.0,
                      kill_timeout: float = 5.0) -> None:
    """Gracefully terminate the OBS process, killing it only if it does not exit."""
    if process is None:
        return
    if process.poll() is not None:
        return
    try:
        process.wait(timeout=timeout)
        print("OBS process terminated.")
        return
    except subprocess.TimeoutExpired:
        pass

    print("OBS did not exit gracefully, killing process...")
    try:
        process.kill()
    except Exception:
        pass
    try:
        process.wait(timeout=kill_timeout)
    except subprocess.TimeoutExpired:
        pass


def kill_external_obs_processes() -> None:
    """Best-effort hard stop of any external ``obs64.exe`` (used for cleanup)."""
    if sys.platform != "win32":  # type: ignore[unreachable]
        return
    try:
        subprocess.run(
            ["taskkill", "/IM", "obs64.exe", "/F"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=0x08000000,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        pass


def safe_close_obs(client: Optional[obsws.ReqClient], process: Optional[subprocess.Popen],
                   *, delete_sentinel_folder: bool = True,
                   kill_stray_processes: bool = False) -> None:
    """Centralised cleanup: stop the recording, disconnect, terminate the process."""
    if client is not None:
        try:
            client.stop_record()
            print("Recording stopped via WebSocket.")
        except Exception as err:
            print(f"Could not stop recording via WebSocket: {err}")
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
        time.sleep(2)

    terminate_process(process)
    if kill_stray_processes:
        kill_external_obs_processes()

    if delete_sentinel_folder:
        delete_sentinel()


def is_process_alive(process: Optional[subprocess.Popen]) -> bool:
    return process is not None and process.poll() is None


def is_obs_recording(client: Optional[obsws.ReqClient]) -> bool:
    if client is None:
        return False
    try:
        status = client.get_record_status()
        return bool(_val(status, "output_active", "outputActive") or False)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# High-level orchestration
# ---------------------------------------------------------------------------

def prepare_session(client: obsws.ReqClient,
                    reset_scene: bool = RESET_SCENE_EACH_RUN,
                    on_progress: Optional[Callable[[str], None]] = None) -> tuple[list, list, list[MonitorInfo]]:
    """Create/activate the profile, collection and (empty) scene and discover devices.

    Leaves the target scene **empty**: sources are only added later, once the
    user has picked what to record (see :func:`apply_all_monitors` /
    :func:`apply_single_monitor`). This lets the whole flow run on a single OBS
    instance without a restart, configuring the scene exactly once.

    Returns ``(mic_devices, output_devices, monitors)``.
    """
    if on_progress:
        on_progress("Configuring profile...")
    ensure_profile(client, PROFILE_NAME)

    if on_progress:
        on_progress("Configuring scene collection...")
    ensure_scene_collection(client, SCENE_COLLECTION_NAME)

    if on_progress:
        on_progress("Preparing scene...")
    ensure_scene(client, SCENE_NAME, reset_scene)

    if on_progress:
        on_progress("Detecting microphones...")
    mic_devices = discover_microphones(client, SCENE_NAME)

    if on_progress:
        on_progress("Detecting audio outputs...")
    output_devices = discover_audio_outputs(client, SCENE_NAME)

    if on_progress:
        on_progress("Detecting monitors...")
    monitors = resolve_monitors(client, SCENE_NAME)

    print(f"\nSession prepared: {len(monitors)} monitor(s), "
          f"{len(mic_devices)} mic(s), {len(output_devices)} output(s).")
    return mic_devices, output_devices, monitors


def apply_all_monitors(client: obsws.ReqClient, monitors: list[MonitorInfo],
                       mic_devices: list, output_devices: list) -> tuple[int, int, int, int]:
    """Configure the scene to capture every monitor (full desktop composite).

    Returns ``(min_x, min_y, canvas_width, canvas_height)``.
    """
    min_x, min_y, canvas_width, canvas_height = calculate_canvas_for_monitors(monitors)
    print(f"\nCalculated canvas: {canvas_width}x{canvas_height}")
    print(f"Virtual origin: minX={min_x}, minY={min_y}")

    apply_video_settings(client, canvas_width, canvas_height, FPS)
    add_microphones(client, SCENE_NAME, mic_devices)
    add_audio_outputs(client, SCENE_NAME, output_devices)
    add_monitors(client, SCENE_NAME, monitors, min_x, min_y)

    client.set_current_program_scene(SCENE_NAME)
    print("\nScene configured for all screens.")
    return min_x, min_y, canvas_width, canvas_height


def apply_single_monitor(client: obsws.ReqClient, monitor: MonitorInfo,
                         mic_devices: list, output_devices: list) -> tuple[int, int]:
    """Configure the scene to capture a single monitor at (0, 0).

    Returns ``(canvas_width, canvas_height)``.
    """
    canvas_width, canvas_height = monitor.width, monitor.height
    apply_video_settings(client, canvas_width, canvas_height, FPS)
    add_microphones(client, SCENE_NAME, mic_devices)
    add_audio_outputs(client, SCENE_NAME, output_devices)
    add_specific_monitor(client, SCENE_NAME, monitor)

    client.set_current_program_scene(SCENE_NAME)
    print(f"\nScene configured for monitor {monitor.index + 1} ({monitor.resolution}).")
    return canvas_width, canvas_height


def fps_for_settings() -> int:
    return FPS
