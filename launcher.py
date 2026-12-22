import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import tkinter as tk
from tkinter import filedialog, scrolledtext, ttk

STEAMVR_BIN = r"C:\Program Files (x86)\Steam\steamapps\common\SteamVR\bin\win64"
STEAM_CONFIG_DIR = r"C:\Program Files (x86)\Steam\config"
STEAMVR_SETTINGS = os.path.join(STEAM_CONFIG_DIR, "steamvr.vrsettings")
DRIVER_DIR = r"C:\CamHandsDriver"
PHONE_STREAM_PORT = 9001
UDP_HOST = "127.0.0.1"
UDP_PORT = 27015

GREEN = "#4ade80"
RED = "#f87171"
MUTED = "#a8aeb8"

BG_SIDEBAR = "#222428"
BG_MAIN = "#2b2d31"
BG_PANEL = "#383b40"
BG_LOG = "#1c1e22"
BTN_BG = "#484c54"
BTN_ACTIVE = "#5b606a"
BTN_ACCENT = "#54657a"
NAV_ACTIVE = "#383b40"
FG_TEXT = "#e8eaed"
BORDER_GRAY = "#4f535c"

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
]


def work_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


SETUP_FLAG = os.path.join(work_dir(), ".camhands_setup_complete.json")
CRASH_LOG = os.path.join(work_dir(), "launcher_crash.log")


def log_crash(text: str) -> None:
    try:
        with open(CRASH_LOG, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        pass


def run_quiet(args, cwd=None, timeout=4):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except Exception:
        return None


def scan_cameras(max_index: int = 7):
    found = []
    try:
        import cv2

        for idx in range(max_index + 1):
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
            if cap is not None and cap.isOpened():
                ret, _ = cap.read()
                if ret:
                    found.append(f"Camera {idx}")
            if cap is not None:
                cap.release()
    except Exception:
        pass
    if not found:
        found = ["Camera 0", "Camera 1", "Camera 2"]
    if "All Cameras (Grid)" not in found:
        found.append("All Cameras (Grid)")
    return found


def is_steamvr_running() -> bool:
    proc = run_quiet(["tasklist", "/FO", "CSV", "/NH"], timeout=3)
    if not proc:
        return False
    out = (proc.stdout or "").lower()
    return '"vrmonitor.exe"' in out or '"vrserver.exe"' in out


def is_phone_connected() -> bool:
    adb_proc = run_quiet(["adb", "devices"], timeout=2)
    if adb_proc and adb_proc.stdout:
        for line in adb_proc.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                return True
    try:
        with socket.create_connection(("127.0.0.1", PHONE_STREAM_PORT), timeout=0.25):
            return True
    except Exception:
        return False


def check_python_installed() -> bool:
    proc = run_quiet([sys.executable, "--version"], timeout=3)
    return bool(proc and proc.returncode == 0)


def check_pip_package(pkg_name: str) -> bool:
    proc = run_quiet(
        [
            sys.executable,
            "-c",
            f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('{pkg_name}') else 1)",
        ],
        timeout=4,
    )
    return bool(proc and proc.returncode == 0)


def check_driver_registered(driver_dir: str = DRIVER_DIR) -> bool:
    vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")
    if not os.path.exists(vrpathreg):
        return False
    proc = run_quiet([vrpathreg], cwd=STEAMVR_BIN, timeout=3)
    if not proc:
        return False
    out = ((proc.stdout or "") + (proc.stderr or "")).lower()
    return "camhands" in out or os.path.normpath(driver_dir).lower() in out


def check_multi_driver_ready() -> bool:
    if not os.path.exists(STEAMVR_SETTINGS):
        return False
    try:
        with open(STEAMVR_SETTINGS, "r", encoding="utf-8") as f:
            data = json.load(f)
        svr = data.get("steamvr", {})
        dnull = data.get("driver_null", {})
        return (
            bool(svr.get("activateMultipleDrivers"))
            and svr.get("forcedDriver") != "null"
            and not bool(dnull.get("enable", False))
        )
    except Exception:
        return False


def remove_virtual_hmd_and_enable_multi_driver(log_fn) -> bool:
    try:
        os.makedirs(STEAM_CONFIG_DIR, exist_ok=True)
        data = {}
        if os.path.exists(STEAMVR_SETTINGS):
            with open(STEAMVR_SETTINGS, "r", encoding="utf-8") as f:
                raw = f.read().strip()
                if raw:
                    data = json.loads(raw)

        steamvr_sec = data.setdefault("steamvr", {})
        steamvr_sec["activateMultipleDrivers"] = True
        if steamvr_sec.get("forcedDriver") == "null":
            del steamvr_sec["forcedDriver"]

        if isinstance(data.get("driver_null"), dict):
            data["driver_null"]["enable"] = False

        with open(STEAMVR_SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=3)

        log_fn("Configured steamvr.vrsettings for multiple drivers (Virtual HMD disabled).")
        return True
    except Exception as exc:
        log_fn(f"Failed to update steamvr.vrsettings: {exc}")
        return False


def draw_green_joints(cv2, frame, points_px) -> None:
    for a, b in HAND_CONNECTIONS:
        if a < len(points_px) and b < len(points_px):
            cv2.line(frame, points_px[a], points_px[b], (0, 210, 70), 2)
    for x, y in points_px:
        cv2.circle(frame, (x, y), 6, (10, 35, 15), -1)
        cv2.circle(frame, (x, y), 4, (0, 255, 80), -1)


def draw_top_mode_banner(cv2, frame, mode: str, cam_idx: int, hand_count: int, udp_active: bool) -> None:
    w = frame.shape[1]
    banner_h = 36
    cv2.rectangle(frame, (0, 0), (w, banner_h), (24, 26, 30), -1)
    cv2.line(frame, (0, banner_h), (w, banner_h), (0, 255, 80), 2)
    udp_txt = "UDP:ON" if udp_active else "UDP:OFF"
    text = f"MODE: {mode.upper()}  |  CAM {cam_idx}  |  HANDS: {hand_count}  |  {udp_txt}"
    cv2.putText(frame, text, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (232, 234, 237), 2)


def detect_fallback_hand_points(cv2, np, frame):
    ycrcb = cv2.cvtColor(frame, cv2.COLOR_BGR2YCrCb)
    mask = cv2.inRange(ycrcb, np.array([0, 133, 77]), np.array([255, 173, 127]))
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.dilate(cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel), kernel, iterations=2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return []
    largest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(largest) < 2500:
        return []

    x, y, w, h = cv2.boundingRect(largest)
    cx, cy = x + w // 2, y + h // 2
    wrist = (cx, min(frame.shape[0] - 8, y + h))
    palm = (cx, cy + h // 6)
    tips = [
        (x, cy),
        (x + w // 5, y + h // 7),
        (cx, y),
        (x + 4 * w // 5, y + h // 7),
        (x + w, cy + h // 4),
    ]
    pts = [wrist, palm]
    for tx, ty in tips:
        pts.append(((palm[0] + tx) // 2, (palm[1] + ty) // 2))
        pts.append((tx, ty))
    return pts


def create_windows_shortcut(shortcut_path: str, target_path: str, args: str = "", working_dir: str = "") -> bool:
    esc = lambda s: s.replace("'", "''")
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{esc(shortcut_path)}'); "
        f"$s.TargetPath = '{esc(target_path)}'; "
        f"$s.Arguments = '{esc(args)}'; "
        f"$s.WorkingDirectory = '{esc(working_dir)}'; "
        "$s.Save()"
    )
    proc = run_quiet(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script], timeout=8)
    return bool(proc and proc.returncode == 0)


# ---------------------------------------------------------------------------
# Hand tracker (formerly tracker_app.py)
# ---------------------------------------------------------------------------
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)
WIN_NAME = "CamHands 2-Hand + Controller Mapper"

cv2 = None
np = None
mp = None
mp_python = None
mp_vision = None


def _ensure_deps() -> None:
    """Import opencv/numpy/mediapipe on first use so the launcher opens without them."""
    global cv2, np, mp, mp_python, mp_vision
    if cv2 is not None and mp_vision is not None:
        return
    import cv2 as _cv2
    import numpy as _np
    import mediapipe as _mp
    from mediapipe.tasks import python as _mp_python
    from mediapipe.tasks.python import vision as _mp_vision

    cv2, np, mp, mp_python, mp_vision = _cv2, _np, _mp, _mp_python, _mp_vision


SETTINGS = {
    "mode": "controller",             # "controller" | "hand_tracking"
    "trigger_from": "index_pinch",    # "index_pinch" | "index_curl"
    "grip_from": "middle_ring_pinky", # "middle_ring_pinky" | "all_fingers_curl"
    "stick_from_palm": True,          # True = palm X/Y drives virtual thumbstick
    "gesture_clicks": True,           # True = gestures click buttons in controller mode
}

MENU_BUTTONS = []


MODEL_PATH = os.path.join(work_dir(), "hand_landmarker.task")


def ensure_model(log=print):
    if not os.path.exists(MODEL_PATH):
        log("Downloading MediaPipe hand_landmarker.task...")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


_sqrt = math.sqrt


def dist_3d(a, b):
    dx, dy, dz = a.x - b.x, a.y - b.y, a.z - b.z
    return _sqrt(dx * dx + dy * dy + dz * dz)


def _clamp01(v):
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def finger_curl(lm, mcp_idx, tip_idx, scale):
    return _clamp01(1.0 - ((dist_3d(lm[tip_idx], lm[mcp_idx]) / scale - 0.35) / 0.85))


def pinch_amount(lm, tip_idx, scale):
    return _clamp01(1.0 - ((dist_3d(lm[4], lm[tip_idx]) / scale - 0.22) / 0.55))


def empty_hand_state():
    return {
        "detected": False,
        "palm": {"x": 0.5, "y": 0.5, "z": 0.0},
        "position_m": {"x": 0.0, "y": 0.0, "z": 0.0},
        "fingers": {"thumb": 0.0, "index": 0.0, "middle": 0.0, "ring": 0.0, "pinky": 0.0},
        "pinches": {"index": 0.0, "middle": 0.0, "ring": 0.0, "pinky": 0.0},
        "stick": {"x": 0.0, "y": 0.0},
        "trigger": 0.0,
        "trigger_click": False,
        "grip": 0.0,
        "grip_click": False,
        "btn_a": False,
        "btn_b": False,
        "btn_stick_click": False,
        "btn_menu": False,
    }


def extract_hand_state(lm, world_lm=None):
    scale = max(dist_3d(lm[0], lm[9]), 1e-5)
    fingers = {
        "thumb": finger_curl(lm, 2, 4, scale),
        "index": finger_curl(lm, 5, 8, scale),
        "middle": finger_curl(lm, 9, 12, scale),
        "ring": finger_curl(lm, 13, 16, scale),
        "pinky": finger_curl(lm, 17, 20, scale),
    }
    pinches = {
        "index": pinch_amount(lm, 8, scale),
        "middle": pinch_amount(lm, 12, scale),
        "ring": pinch_amount(lm, 16, scale),
        "pinky": pinch_amount(lm, 20, scale),
    }

    raw_trigger = pinches["index"] if SETTINGS["trigger_from"] == "index_pinch" else fingers["index"]
    if SETTINGS["grip_from"] == "all_fingers_curl":
        raw_grip = sum(fingers.values()) / 5.0
    else:
        raw_grip = (fingers["middle"] + fingers["ring"] + fingers["pinky"]) / 3.0

    palm = lm[9]
    palm_scale = max(scale, 1e-4)

    # Approximate 3D positional offset (meters-like scale) relative to center of view
    # Larger palm_scale means hand is closer to camera (smaller z distance)
    approx_depth = min(2.5, max(0.2, 0.85 / palm_scale))
    pos_x = float((palm.x - 0.5) * approx_depth)
    pos_y = float((0.5 - palm.y) * approx_depth)
    pos_z = float(approx_depth)

    if world_lm and len(world_lm) > 9:
        pos_z = float(round(pos_z + world_lm[9].z, 3))

    if SETTINGS["stick_from_palm"]:
        stick_x = min(1.0, max(-1.0, (palm.x - 0.5) * 3.0))
        stick_y = min(1.0, max(-1.0, (0.5 - palm.y) * 3.0))
    else:
        stick_x, stick_y = 0.0, 0.0

    controller_active = SETTINGS["mode"] == "controller"
    clicks_enabled = controller_active and SETTINGS["gesture_clicks"]

    trigger = _clamp01(raw_trigger) if controller_active else 0.0
    grip = _clamp01(raw_grip) if controller_active else 0.0

    btn_a = clicks_enabled and (pinches["middle"] > 0.72)
    btn_b = clicks_enabled and (pinches["ring"] > 0.72)
    btn_stick_click = clicks_enabled and (pinches["pinky"] > 0.72)
    btn_menu = clicks_enabled and (
        fingers["pinky"] < 0.35
        and fingers["index"] > 0.65
        and fingers["middle"] > 0.65
        and fingers["ring"] > 0.65
    )

    return {
        "detected": True,
        "palm": {"x": round(palm.x, 3), "y": round(palm.y, 3), "z": round(palm.z, 3)},
        "position_m": {
            "x": round(pos_x, 3),
            "y": round(pos_y, 3),
            "z": round(pos_z, 3),
        },
        "fingers": {k: round(v, 3) for k, v in fingers.items()},
        "pinches": {k: round(v, 3) for k, v in pinches.items()},
        "stick": {"x": round(stick_x, 3), "y": round(stick_y, 3)},
        "trigger": round(trigger, 3),
        "trigger_click": clicks_enabled and (trigger > 0.72),
        "grip": round(grip, 3),
        "grip_click": clicks_enabled and (grip > 0.75),
        "btn_a": btn_a,
        "btn_b": btn_b,
        "btn_stick_click": btn_stick_click,
        "btn_menu": btn_menu,
    }


def toggle_setting(key):
    if key == "mode":
        SETTINGS["mode"] = "hand_tracking" if SETTINGS["mode"] == "controller" else "controller"
    elif key == "trigger_from":
        SETTINGS["trigger_from"] = "index_curl" if SETTINGS["trigger_from"] == "index_pinch" else "index_pinch"
    elif key == "grip_from":
        SETTINGS["grip_from"] = "all_fingers_curl" if SETTINGS["grip_from"] == "middle_ring_pinky" else "middle_ring_pinky"
    elif key == "stick_from_palm":
        SETTINGS["stick_from_palm"] = not SETTINGS["stick_from_palm"]
    elif key == "gesture_clicks":
        SETTINGS["gesture_clicks"] = not SETTINGS["gesture_clicks"]


def on_mouse(event, x, y, flags, param):
    if event == cv2.EVENT_LBUTTONDOWN:
        for x1, y1, x2, y2, key in MENU_BUTTONS:
            if x1 <= x <= x2 and y1 <= y <= y2:
                toggle_setting(key)


def draw_settings_bar(frame):
    global MENU_BUTTONS
    MENU_BUTTONS = []
    items = [
        ("mode", f"[M] Mode: {SETTINGS['mode']}"),
        ("trigger_from", f"[1] Trig: {SETTINGS['trigger_from']}"),
        ("grip_from", f"[2] Grip: {SETTINGS['grip_from']}"),
        ("stick_from_palm", f"[3] Stick: {'ON' if SETTINGS['stick_from_palm'] else 'OFF'}"),
        ("gesture_clicks", f"[4] Clicks: {'ON' if SETTINGS['gesture_clicks'] else 'OFF'}"),
    ]
    x_cursor = 10
    y1, y2 = 8, 36
    for key, label in items:
        text_w = max(115, len(label) * 7 + 12)
        x2 = x_cursor + text_w
        cv2.rectangle(frame, (x_cursor, y1), (x2, y2), (40, 40, 40), -1)
        cv2.rectangle(frame, (x_cursor, y1), (x2, y2), (0, 255, 200), 1)
        cv2.putText(frame, label, (x_cursor + 6, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1)
        MENU_BUTTONS.append((x_cursor, y1, x2, y2, key))
        x_cursor = x2 + 6


def draw_hand_green_overlay(frame, lm, label, pos_m):
    h, w = frame.shape[:2]
    # Bright green dots on every tracked landmark for both hands
    for pt in lm:
        cx, cy = int(pt.x * w), int(pt.y * h)
        cv2.circle(frame, (cx, cy), 4, (0, 255, 0), -1)

    # Crosshair at palm knuckle (landmark 9) for positional tracking
    px, py = int(lm[9].x * w), int(lm[9].y * h)
    cv2.line(frame, (px - 10, py), (px + 10, py), (0, 255, 0), 1)
    cv2.line(frame, (px, py - 10), (px, py + 10), (0, 255, 0), 1)

    wrist = lm[0]
    wx, wy = int(wrist.x * w), int(wrist.y * h)
    cv2.putText(
        frame,
        f"{label.upper()} ({pos_m['x']:+.2f}, {pos_m['y']:+.2f}, z={pos_m['z']:.2f})",
        (max(10, wx - 40), max(48, wy - 10)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (0, 255, 0),
        2,
    )


INFER_WIDTH = 416      # frame width fed to MediaPipe (it resizes to ~224 internally anyway)
DISPLAY_EVERY = 2      # draw/show every Nth frame; tracking + UDP still run on every frame


MARKER_M = 0.16          # measure the printed black square (metres) and set it here
HEAD_PORT = 27016

def grab_vr_view():
    import cv2
    import numpy as np
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    u = ctypes.windll.user32
    u.SetProcessDPIAware()
    h = u.FindWindowW(None, "VR View")
    if not h:
        return None                      # never send the desktop
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    u.GetClientRect(h, ctypes.byref(r))
    u.ClientToScreen(h, ctypes.byref(p))
    if r.right <= 0 or r.bottom <= 0:
        return None
    img = ImageGrab.grab((p.x, p.y, p.x + r.right, p.y + r.bottom), all_screens=True).convert("RGB")
    img.thumbnail((1280, 720))
    return cv2.imencode(".jpg", np.array(img)[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 55])[1].tobytes()

def write_marker() -> None:
    """Creates marker.png next to the launcher (print it for head tracking)."""
    import cv2
    path = os.path.join(work_dir(), "marker.png")
    if not os.path.exists(path):
        m = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), 0, 1000)
        cv2.imwrite(path, cv2.copyMakeBorder(m, 150, 150, 150, 150, cv2.BORDER_CONSTANT, value=255))


class PhoneLink:
    """Behaves like cv2.VideoCapture so the tracker can use the phone camera."""
    def __init__(self, ip, log=print):
        import cv2
        write_marker()
        self.sock = socket.create_connection((ip, 9100), timeout=5)
        self.log, self.alive, self.seen = log, True, False
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50))
        threading.Thread(target=self._send_view, daemon=True).start()

    def _send_view(self):
        while self.alive:
            try:
                j = grab_vr_view()
                if j:
                    self.sock.sendall(struct.pack("!I", len(j)) + j)
            except Exception as exc:
                self.log(f"VR view stopped: {exc}")
                return
            threading.Event().wait(0.03)

    def _recv(self, n):
        b = bytearray()
        while len(b) < n:
            d = self.sock.recv(n - len(b))
            if not d:
                raise ConnectionError("phone closed")
            b += d
        return bytes(b)

    def _head_pose(self, frame):
        import cv2
        import numpy as np
        corners, ids, _ = self.detector.detectMarkers(frame)
        if ids is None or 0 not in ids.flatten():
            return
        c = corners[list(ids.flatten()).index(0)].reshape(4, 2)
        h, w = frame.shape[:2]
        k = np.array([[0.9 * w, 0, w / 2], [0, 0.9 * w, h / 2], [0, 0, 1]])   # approximate lens
        s = MARKER_M / 2
        obj = np.array([[-s, s, 0], [s, s, 0], [s, -s, 0], [-s, -s, 0]], np.float32)
        ok, rvec, tvec = cv2.solvePnP(obj, c, k, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        if not ok:
            return
        rot = cv2.Rodrigues(rvec)[0].T
        pos = (-rot @ tvec).ravel()
        self.udp.sendto(json.dumps({"head_position_m": pos.tolist(), "head_rotation": rot.tolist()}).encode(),
                        ("127.0.0.1", HEAD_PORT))
        if not self.seen:
            self.seen = True
            self.log(f"Marker found, head pose sending. Position: {pos.round(2).tolist()} m")

    def read(self):
        import cv2
        import numpy as np
        try:
            n = struct.unpack("!I", self._recv(4))[0]
            if not 0 < n <= 3_000_000:
                return False, None
            frame = cv2.imdecode(np.frombuffer(self._recv(n), np.uint8), cv2.IMREAD_COLOR)
        except OSError:
            return False, None
        if frame is not None:
            self._head_pose(frame)
        return frame is not None, frame

    def isOpened(self):
        return self.alive

    def release(self):
        self.alive = False
        self.sock.close()

def open_camera(source: str):
    if source.startswith("phone:"):
        return PhoneLink(source[6:])
    if source.isdigit():
        cap = cv2.VideoCapture(int(source), cv2.CAP_DSHOW)
        if cap.isOpened():
            # MJPG + small buffer = high FPS and no stale queued frames over USB
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 60)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    else:
        cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {source}")
    return cap


class _LatestFrameReader(threading.Thread):
    """Reads the camera on its own thread so inference always gets the newest frame
    and never waits on (or falls behind) the camera."""

    def __init__(self, cap):
        super().__init__(daemon=True)
        self.cap = cap
        self._frame = None
        self._seq = 0
        self._cond = threading.Condition()
        self._running = True

    def run(self):
        while self._running:
            ok, frame = self.cap.read()
            if not ok or frame is None:
                time.sleep(0.005)
                continue
            with self._cond:
                self._frame = frame
                self._seq += 1
                self._cond.notify()

    def get(self, last_seq, timeout=0.1):
        with self._cond:
            if self._seq == last_seq:
                self._cond.wait(timeout)
            if self._seq == last_seq:
                return None, last_seq
            return self._frame, self._seq

    def stop(self):
        self._running = False


HOLD_SEC = 0.30        # keep a lost hand alive (predicted) for this long before reporting it gone
PREDICT_GAIN = 0.6     # fraction of measured velocity used when extrapolating
SLOT_MATCH_DIST = 0.25 # max normalized palm distance to treat a hand as the same one as last frame


class _HandTrack:
    """Remembers one hand slot so brief detection dropouts can be bridged by prediction."""

    def __init__(self):
        self.state = None
        self.t_seen = -1e9
        self.palm = (0.5, 0.5)
        self.pos = (0.0, 0.0, 0.0)
        self.vel = (0.0, 0.0, 0.0)
        self.pvel = (0.0, 0.0)

    def recently_seen(self, now, window):
        return self.state is not None and (now - self.t_seen) <= window

    def update(self, state, now):
        p = state["position_m"]
        pos = (p["x"], p["y"], p["z"])
        palm = (state["palm"]["x"], state["palm"]["y"])
        if self.state is not None:
            dt = now - self.t_seen
            if 0.001 < dt < 0.25:
                nv = tuple((pos[i] - self.pos[i]) / dt for i in range(3))
                npv = tuple((palm[i] - self.palm[i]) / dt for i in range(2))
                # blend so one noisy frame doesn't fling the prediction
                self.vel = tuple(0.5 * self.vel[i] + 0.5 * nv[i] for i in range(3))
                self.pvel = tuple(0.5 * self.pvel[i] + 0.5 * npv[i] for i in range(2))
        else:
            self.vel, self.pvel = (0.0, 0.0, 0.0), (0.0, 0.0)
        self.state, self.t_seen, self.pos, self.palm = state, now, pos, palm

    def predict(self, now):
        """Extrapolated state while within HOLD_SEC of the last real detection, else None."""
        if self.state is None:
            return None
        dt = now - self.t_seen
        if dt > HOLD_SEC:
            return None
        k = PREDICT_GAIN * dt
        st = dict(self.state)
        px, py = self.palm[0] + self.pvel[0] * k, self.palm[1] + self.pvel[1] * k
        st["palm"] = {"x": round(px, 3), "y": round(py, 3), "z": self.state["palm"]["z"]}
        st["position_m"] = {
            "x": round(self.pos[0] + self.vel[0] * k, 3),
            "y": round(self.pos[1] + self.vel[1] * k, 3),
            "z": round(self.pos[2] + self.vel[2] * k, 3),
        }
        if SETTINGS["stick_from_palm"]:
            st["stick"] = {
                "x": round(min(1.0, max(-1.0, (px - 0.5) * 3.0)), 3),
                "y": round(min(1.0, max(-1.0, (0.5 - py) * 3.0)), 3),
            }
        return st


def _assign_slots(hands, tracks, now):
    """hands: list of (palm_xy, label_guess). Returns a slot name ('left'/'right') per hand.

    MediaPipe's left/right label flips under fast motion, which made a controller vanish.
    When we already know where each hand was, match by position instead of by label."""
    window = HOLD_SEC + 0.2
    known = {n: t.palm for n, t in tracks.items() if t.recently_seen(now, window)}

    def d(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    if len(hands) == 2 and len(known) == 2:
        (p0, _), (p1, _) = hands
        straight = d(p0, known["left"]) + d(p1, known["right"])
        swapped = d(p0, known["right"]) + d(p1, known["left"])
        return ["left", "right"] if straight <= swapped else ["right", "left"]

    slots, used = [], set()
    for palm, label in hands:
        slot = None
        if known:
            near = min(known, key=lambda n: d(palm, known[n]))
            if d(palm, known[near]) < SLOT_MATCH_DIST and near not in used:
                slot = near
        if slot is None or slot in used:
            slot = label if label not in used else ("left" if label == "right" else "right")
        used.add(slot)
        slots.append(slot)
    return slots


def run_tracker(source, should_stop=lambda: False, get_mode=lambda: "Hand Tracking",
                show_window=lambda: True, log=print):
    """Run the tracker until should_stop() is True or 'q' is pressed.

    Modes: "Hand Tracking" (detect + UDP), "Skeleton Overlay" (detect, no UDP),
           "Preview Only" (camera only), "Mirror View" (mirrored detect, no UDP).
    """
    _ensure_deps()
    ensure_model(log)
    cv2.setUseOptimized(True)
    cap = open_camera(str(source))
    reader = _LatestFrameReader(cap)
    reader.start()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dumps = json.dumps

    options = mp_vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=mp_vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=0.25,
        min_hand_presence_confidence=0.25,
        min_tracking_confidence=0.25,
    )

    tracks = {"left": _HandTrack(), "right": _HandTrack()}
    window_open = False
    t0 = time.perf_counter()
    last_ts = -1
    last_seq = 0
    frame_idx = 0
    fps, fps_t, fps_n = 0.0, t0, 0
    srgb = mp.ImageFormat.SRGB

    try:
        with mp_vision.HandLandmarker.create_from_options(options) as landmarker:

            def detect(img, width):
                nonlocal last_ts
                ih, iw = img.shape[:2]
                if width and iw > width:
                    img = cv2.resize(img, (width, int(ih * width / iw)), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                ts_ms = max(int((time.perf_counter() - t0) * 1000), last_ts + 1)
                last_ts = ts_ms
                return landmarker.detect_for_video(mp.Image(image_format=srgb, data=rgb), ts_ms)

            while not should_stop():
                frame, last_seq = reader.get(last_seq)
                if frame is None:
                    continue
                frame_idx += 1
                fps_n += 1

                mode = get_mode()
                if mode == "Mirror View":
                    frame = cv2.flip(frame, 1)

                now = time.perf_counter()
                hands_payload = {"left": empty_hand_state(), "right": empty_hand_state()}
                drawn = []
                detected = 0     # real detections this frame
                predicted = 0    # slots bridged by prediction

                if mode != "Preview Only":
                    result = detect(frame, INFER_WIDTH)
                    if not result.hand_landmarks and any(t.recently_seen(now, 1.0) for t in tracks.values()):
                        # lost a hand we were just tracking: retry once on the full-resolution frame
                        result = detect(frame, 0)

                    found = []
                    world_list = result.hand_world_landmarks or []
                    for idx, lm in enumerate(result.hand_landmarks or []):
                        label = "right" if idx == 0 else "left"
                        if result.handedness and idx < len(result.handedness) and result.handedness[idx]:
                            handed_name = result.handedness[idx][0].category_name.lower()
                            if handed_name in ("left", "right"):
                                label = handed_name
                        w_lm = world_list[idx] if idx < len(world_list) else None
                        found.append((lm, w_lm, (lm[9].x, lm[9].y), label))

                    slots = _assign_slots([(f[2], f[3]) for f in found], tracks, now) if found else []
                    seen = set()
                    for (lm, w_lm, _palm, _label), slot in zip(found, slots):
                        state = extract_hand_state(lm, w_lm)
                        tracks[slot].update(state, now)
                        hands_payload[slot] = state
                        drawn.append((lm, slot, state["position_m"]))
                        seen.add(slot)
                        detected += 1

                    for slot, trk in tracks.items():
                        if slot not in seen:
                            pred = trk.predict(now)
                            if pred is not None:
                                hands_payload[slot] = pred
                                predicted += 1

                udp_on = mode == "Hand Tracking"
                if udp_on:
                    packet = {
                        "ts": round(time.time(), 3),
                        "hands_detected": detected + predicted,
                        "settings": SETTINGS,
                        "left": hands_payload["left"],
                        "right": hands_payload["right"],
                    }
                    try:
                        sock.sendto(dumps(packet, separators=(",", ":")).encode("utf-8"), (UDP_HOST, UDP_PORT))
                    except OSError:
                        pass

                now = time.perf_counter()
                if now - fps_t >= 0.5:
                    fps = fps_n / (now - fps_t)
                    fps_t, fps_n = now, 0

                if show_window():
                    if frame_idx % DISPLAY_EVERY == 0:
                        if not window_open:
                            cv2.namedWindow(WIN_NAME)
                            cv2.setMouseCallback(WIN_NAME, on_mouse)
                            window_open = True
                        for lm, label, pos in drawn:
                            draw_hand_green_overlay(frame, lm, label, pos)
                        draw_settings_bar(frame)
                        l_state, r_state = hands_payload["left"], hands_payload["right"]
                        cv2.putText(
                            frame,
                            f"{mode.upper()} | {fps:.0f} FPS | UDP:{'ON' if udp_on else 'OFF'} | Hands: {detected}/2"
                            f"{' +%d predicted' % predicted if predicted else ''} | "
                            f"L T:{l_state['trigger']:.2f} G:{l_state['grip']:.2f}",
                            (10, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (0, 255, 0), 1,
                        )
                        cv2.putText(
                            frame,
                            f"R T:{r_state['trigger']:.2f} G:{r_state['grip']:.2f} "
                            f"A:{int(r_state['btn_a'])} B:{int(r_state['btn_b'])}",
                            (10, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.46, (0, 255, 0), 1,
                        )
                        cv2.imshow(WIN_NAME, frame)
                        key = cv2.waitKey(1) & 0xFF
                        if key == ord("q"):
                            break
                        elif key == ord("m"):
                            toggle_setting("mode")
                        elif key == ord("1"):
                            toggle_setting("trigger_from")
                        elif key == ord("2"):
                            toggle_setting("grip_from")
                        elif key == ord("3"):
                            toggle_setting("stick_from_palm")
                        elif key == ord("4"):
                            toggle_setting("gesture_clicks")
                elif window_open:
                    try:
                        cv2.destroyWindow(WIN_NAME)
                    except Exception:
                        pass
                    window_open = False
    finally:
        reader.stop()
        reader.join(timeout=1.0)
        cap.release()
        sock.close()
        if window_open:
            try:
                cv2.destroyWindow(WIN_NAME)
            except Exception:
                pass


class CamHandsApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("camhands")
        self.root.geometry("820x570")
        self.root.configure(bg=BG_MAIN)
        self.root.report_callback_exception = lambda et, ev, tb: self.write_log(f"UI error: {ev}")

        self._busy = False
        self._decoding = False
        self._tracking = False
        self._show_camera_window = True
        self._poll_id = None
        self._available_cam_indices = [0, 1, 2]

        self.driver_dir_var = tk.StringVar(value=DRIVER_DIR)
        self.mode_var = tk.StringVar(value="Hand Tracking")
        self._active_mode = "Hand Tracking"
        self.port_var = tk.StringVar(value=str(PHONE_STREAM_PORT))
        self.nav_buttons = {}
        self.pages = {}

        # Left Sidebar (Original UI)
        self.sidebar = tk.Frame(root, width=185, bg=BG_SIDEBAR)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        tk.Label(
            self.sidebar,
            text="camhands",
            font=("Segoe UI", 15, "bold"),
            bg=BG_SIDEBAR,
            fg=FG_TEXT,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(16, 2))

        tk.Label(
            self.sidebar,
            text="Open-Source VR Tracker",
            font=("Segoe UI", 8),
            bg=BG_SIDEBAR,
            fg=MUTED,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 14))

        nav_items = [
            ("launcher", "Launcher & Camera"),
            ("video", "Video Decoder"),
            ("shortcuts", "Homescreen & Bar"),
            ("opensource", "Open-Source Info"),
        ]
        for key, label in nav_items:
            btn = tk.Button(
                self.sidebar,
                text=label,
                command=lambda k=key: self.show_page(k),
                bg=BG_SIDEBAR,
                fg=FG_TEXT,
                activebackground=NAV_ACTIVE,
                activeforeground=FG_TEXT,
                relief="flat",
                bd=0,
                anchor="w",
                padx=16,
                pady=10,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
            )
            btn.pack(fill="x", pady=1)
            self.nav_buttons[key] = btn

        # Bottom sidebar live status badges (Original UI)
        side_footer = tk.Frame(self.sidebar, bg=BG_SIDEBAR)
        side_footer.pack(side="bottom", fill="x", padx=12, pady=12)

        self.steam_lbl = tk.Label(
            side_footer,
            text="● SteamVR: Checking",
            font=("Segoe UI", 8, "bold"),
            bg=BG_SIDEBAR,
            fg=RED,
            anchor="w",
        )
        self.steam_lbl.pack(fill="x", pady=2)

        self.phone_lbl = tk.Label(
            side_footer,
            text="● Phone Not Connected",
            font=("Segoe UI", 8, "bold"),
            bg=BG_SIDEBAR,
            fg=RED,
            anchor="w",
        )
        self.phone_lbl.pack(fill="x", pady=2)

        self.tracker_lbl = tk.Label(
            side_footer,
            text="● Tracker: Stopped",
            font=("Segoe UI", 8, "bold"),
            bg=BG_SIDEBAR,
            fg=MUTED,
            anchor="w",
        )
        self.tracker_lbl.pack(fill="x", pady=2)

        self.setup_lbl = tk.Label(
            side_footer,
            text=self.setup_status_text(),
            font=("Segoe UI", 8),
            bg=BG_SIDEBAR,
            fg=MUTED,
            anchor="w",
        )
        self.setup_lbl.pack(fill="x", pady=(4, 0))

        # Main Content Area + Shared Console Log at bottom
        right_container = tk.Frame(root, bg=BG_MAIN)
        right_container.pack(side="right", fill="both", expand=True)

        self.content_area = tk.Frame(right_container, bg=BG_MAIN)
        self.content_area.pack(fill="both", expand=True, padx=14, pady=(12, 6))

        for key in ("launcher", "video", "shortcuts", "opensource"):
            frame = tk.Frame(self.content_area, bg=BG_MAIN)
            frame.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.pages[key] = frame

        self.build_launcher_page(self.pages["launcher"])
        self.build_video_page(self.pages["video"])
        self.build_shortcuts_page(self.pages["shortcuts"])
        self.build_opensource_page(self.pages["opensource"])

        self.log = scrolledtext.ScrolledText(
            right_container,
            height=9,
            state="disabled",
            bg=BG_LOG,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief="flat",
            font=("Consolas", 9),
        )
        self.log.pack(fill="x", padx=14, pady=(0, 12))

        self.show_page("launcher")
        self.write_log("Ready.")
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(150, self._startup_tasks)

    def _startup_tasks(self) -> None:
        self.refresh_all_status_async()
        self.refresh_cameras_async()
        self.poll_live_status()

    def on_close(self) -> None:
        self._decoding = False
        self._tracking = False
        if self._poll_id is not None:
            try:
                self.root.after_cancel(self._poll_id)
            except Exception:
                pass
        self.root.destroy()

    def show_page(self, key: str) -> None:
        for k, btn in self.nav_buttons.items():
            btn.configure(bg=NAV_ACTIVE if k == key else BG_SIDEBAR)
        self.pages[key].tkraise()

    def make_button(self, parent, text, command, bg=BTN_BG, width=16):
        return tk.Button(
            parent,
            text=text,
            command=command,
            width=width,
            bg=bg,
            fg=FG_TEXT,
            activebackground=BTN_ACTIVE,
            activeforeground=FG_TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )

    def build_launcher_page(self, parent) -> None:
        status_card = tk.Frame(parent, bg=BG_PANEL, highlightbackground=BORDER_GRAY, highlightthickness=1)
        status_card.pack(fill="x", pady=(0, 8))

        top_row = tk.Frame(status_card, bg=BG_PANEL)
        top_row.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(
            top_row,
            text="Services & Dependencies",
            font=("Segoe UI", 9, "bold"),
            bg=BG_PANEL,
            fg=FG_TEXT,
        ).pack(side="left")
        self.make_button(top_row, "Refresh Status", self.refresh_all_status_async, bg=BTN_BG, width=14).pack(
            side="right"
        )

        self.service_items = {}
        services = ["python", "cv2", "mediapipe", "numpy", "driver", "multi_drv"]
        labels = {
            "python": "Python",
            "cv2": "opencv",
            "mediapipe": "mediapipe",
            "numpy": "numpy",
            "driver": "Driver (C:)",
            "multi_drv": "Multi-Driver",
        }
        pills_row = tk.Frame(status_card, bg=BG_PANEL)
        pills_row.pack(fill="x", padx=10, pady=(0, 8))

        for key in services:
            lbl = tk.Label(
                pills_row,
                text=f"● {labels[key]}",
                font=("Segoe UI", 8, "bold"),
                bg=BG_LOG,
                fg=RED,
                padx=6,
                pady=3,
            )
            lbl.pack(side="left", padx=(0, 5))
            self.service_items[key] = (lbl, labels[key])

        ctrl_card = tk.Frame(parent, bg=BG_PANEL, highlightbackground=BORDER_GRAY, highlightthickness=1)
        ctrl_card.pack(fill="x")

        # Driver Row (C:\CamHandsDriver)
        drv_row = tk.Frame(ctrl_card, bg=BG_PANEL)
        drv_row.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(drv_row, text="Driver:", font=("Segoe UI", 9, "bold"), bg=BG_PANEL, fg=FG_TEXT).pack(
            side="left", padx=(0, 6)
        )
        tk.Entry(drv_row, textvariable=self.driver_dir_var, width=26, bg=BG_LOG, fg=FG_TEXT, relief="flat").pack(
            side="left", padx=(0, 6)
        )
        self.make_button(drv_row, "Browse", self.browse_driver_folder, bg=BTN_BG, width=8).pack(side="left", padx=(0, 6))
        self.make_button(drv_row, "Add Driver (C:)", self.add_driver_async, bg=BTN_ACCENT, width=14).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(drv_row, "Remove Driver", self.remove_driver_async, bg=BTN_BG, width=13).pack(side="left")

        # Setup & SteamVR Row
        row1 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row1.pack(fill="x", padx=10, pady=(0, 6))

        self.make_button(row1, "One-Time Setup", self.run_one_time_setup_async, bg=BTN_ACCENT, width=16).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Multi-Driver Only", self.enable_multi_driver_async, bg=BTN_BG, width=17).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Launch SteamVR", self.launch_steamvr, bg=BTN_BG, width=15).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Reset Setup", self.reset_setup_flag, bg=BTN_BG, width=12).pack(side="left")

        # Camera & Tracker Row
        row2 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row2.pack(fill="x", padx=10, pady=(0, 6))

        tk.Label(row2, text="Camera:", font=("Segoe UI", 9, "bold"), bg=BG_PANEL, fg=FG_TEXT).pack(
            side="left", padx=(0, 6)
        )
        self.camera_var = tk.StringVar(value="Camera 0")
        self.camera_combo = ttk.Combobox(
            row2,
            textvariable=self.camera_var,
            values=["Camera 0", "Camera 1", "Camera 2", "All Cameras (Grid)"],
            state="readonly",
            width=17,
        )
        self.camera_combo.pack(side="left", padx=(0, 6))

        self.make_button(row2, "Scan", self.refresh_cameras_async, bg=BTN_BG, width=7).pack(side="left", padx=(0, 6))
        self.make_button(row2, "Show Camera", self.toggle_show_camera, bg=BTN_BG, width=12).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row2, "Run Tracker", self.start_tracker, bg=BTN_ACCENT, width=12).pack(side="left", padx=(0, 6))
        self.make_button(row2, "Stop", self.stop_tracker, bg=BTN_BG, width=7).pack(side="left")

        # Mode Row
        row3 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row3.pack(fill="x", padx=10, pady=(0, 10))

        tk.Label(row3, text="Mode:", font=("Segoe UI", 9, "bold"), bg=BG_PANEL, fg=FG_TEXT).pack(
            side="left", padx=(0, 6)
        )
        mode_combo = ttk.Combobox(
            row3,
            textvariable=self.mode_var,
            values=["Hand Tracking", "Skeleton Overlay", "Preview Only", "Mirror View"],
            state="readonly",
            width=17,
        )
        mode_combo.pack(side="left", padx=(0, 6))
        mode_combo.bind("<<ComboboxSelected>>", self.on_mode_changed)

        self.make_button(row3, "SteamVR + Tracker", self.launch_all, bg=BTN_BG, width=18).pack(side="left")

    def build_video_page(self, parent) -> None:
        card = tk.Frame(parent, bg=BG_PANEL, highlightbackground=BORDER_GRAY, highlightthickness=1)
        card.pack(fill="both", expand=True)

        tk.Label(
            card,
            text="Stream & Frame Decoder (TCP JPEG / Camera Preview)",
            font=("Segoe UI", 10, "bold"),
            bg=BG_PANEL,
            fg=FG_TEXT,
        ).pack(anchor="w", padx=12, pady=(10, 4))

        tk.Label(
            card,
            text="Listens on TCP port 9001 for length-prefixed JPEG frames (e.g. from your APK over USB/Wi-Fi) and decodes them via OpenCV.",
            font=("Segoe UI", 8),
            bg=BG_PANEL,
            fg=MUTED,
        ).pack(anchor="w", padx=12, pady=(0, 8))

        row = tk.Frame(card, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=(0, 10))

        tk.Label(row, text="Port:", font=("Segoe UI", 9, "bold"), bg=BG_PANEL, fg=FG_TEXT).pack(
            side="left", padx=(0, 4)
        )
        tk.Entry(row, textvariable=self.port_var, width=8, bg=BG_LOG, fg=FG_TEXT, relief="flat").pack(
            side="left", padx=(0, 10)
        )

        self.make_button(row, "Start Decoder", self.start_decoder, bg=BTN_ACCENT, width=15).pack(
            side="left", padx=(0, 8)
        )
        self.make_button(row, "Stop Decoder", self.stop_decoder, bg=BTN_BG, width=14).pack(
            side="left", padx=(0, 8)
        )
        self.make_button(row, "ADB Reverse 9001", self.run_adb_reverse, bg=BTN_BG, width=17).pack(side="left")

    def build_shortcuts_page(self, parent) -> None:
        card = tk.Frame(parent, bg=BG_PANEL, highlightbackground=BORDER_GRAY, highlightthickness=1)
        card.pack(fill="both", expand=True)

        tk.Label(
            card,
            text="Homescreen (Desktop) & Bottom Bar Shortcuts",
            font=("Segoe UI", 10, "bold"),
            bg=BG_PANEL,
            fg=FG_TEXT,
        ).pack(anchor="w", padx=12, pady=(10, 4))

        tk.Label(
            card,
            text="Create a shortcut on your Desktop (homescreen) or pin/place a quick shortcut in a Start/Taskbar launcher folder.",
            font=("Segoe UI", 8),
            bg=BG_PANEL,
            fg=MUTED,
        ).pack(anchor="w", padx=12, pady=(0, 10))

        row = tk.Frame(card, bg=BG_PANEL)
        row.pack(fill="x", padx=12, pady=(0, 8))

        self.make_button(row, "Add to Homescreen (Desktop)", self.add_desktop_shortcut, bg=BTN_ACCENT, width=24).pack(
            side="left", padx=(0, 8)
        )
        self.make_button(row, "Add to Bottom Bar / Pin", self.add_taskbar_shortcut, bg=BTN_BG, width=24).pack(
            side="left"
        )

        tk.Label(
            card,
            text="Note: On Windows, 'Add to Bottom Bar / Pin' creates a shortcut in your Start Menu/Launcher folder and opens it so you can click 'Pin to taskbar' right away.",
            font=("Segoe UI", 8),
            bg=BG_PANEL,
            fg=MUTED,
            wraplength=520,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(4, 0))

    def build_opensource_page(self, parent) -> None:
        card = tk.Frame(parent, bg=BG_PANEL, highlightbackground=BORDER_GRAY, highlightthickness=1)
        card.pack(fill="both", expand=True)

        tk.Label(
            card,
            text="Open-Source Contributor & User Tools",
            font=("Segoe UI", 10, "bold"),
            bg=BG_PANEL,
            fg=FG_TEXT,
        ).pack(anchor="w", padx=12, pady=(10, 6))

        info = (
            "• UDP Telemetry: 127.0.0.1:27015 (JSON hand pose & gesture state to driver_camhands.dll)\n"
            "• Video / Sensor Stream: TCP port 9001 (640x480 low-RAM mobile camera + gyroscope)\n"
            "• Driver Folder: C:\\CamHandsDriver (Virtual HMD disabled; multi-driver enabled)\n"
            "• Non-admin distribution: Ship Start_CamHands.bat + launcher.py for users with Smart App Control enabled."
        )
        tk.Label(
            card,
            text=info,
            font=("Segoe UI", 8),
            bg=BG_PANEL,
            fg=FG_TEXT,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 10))

        row = tk.Frame(card, bg=BG_PANEL)
        row.pack(fill="x", padx=12)
        self.make_button(row, "Open Project Folder", self.open_project_folder, bg=BTN_BG, width=20).pack(
            side="left", padx=(0, 8)
        )
        self.make_button(row, "Check ADB Devices", self.check_adb_devices, bg=BTN_BG, width=18).pack(side="left")

    def setup_status_text(self) -> str:
        return "Setup: Complete" if os.path.exists(SETUP_FLAG) else "Setup: Needed"

    def write_log(self, text: str) -> None:
        def _append():
            if not self.root.winfo_exists():
                return
            self.log.configure(state="normal")
            self.log.insert("end", text + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")

        try:
            self.root.after(0, _append)
        except Exception:
            pass

    def run_cmd(self, cmd_args, cwd=None) -> bool:
        self.write_log("> " + " ".join(cmd_args))
        proc = subprocess.run(cmd_args, cwd=cwd, capture_output=True, text=True)
        if proc.stdout.strip():
            self.write_log(proc.stdout.strip())
        if proc.stderr.strip():
            self.write_log(proc.stderr.strip())
        return proc.returncode == 0

    def set_service_ui(self, key: str, ok: bool) -> None:
        lbl, title = self.service_items[key]
        lbl.configure(text=f"● {title}", fg=GREEN if ok else RED)

    def browse_driver_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=r"C:\\", title="Select CamHands Driver Folder")
        if chosen:
            self.driver_dir_var.set(os.path.normpath(chosen))

    def add_driver_async(self) -> None:
        drv_path = os.path.normpath(self.driver_dir_var.get().strip() or DRIVER_DIR)
        vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")

        def _worker():
            if is_steamvr_running():
                self.write_log("Close SteamVR before registering a driver.")
            remove_virtual_hmd_and_enable_multi_driver(self.write_log)
            if not os.path.exists(vrpathreg):
                self.write_log(f"vrpathreg.exe not found at {vrpathreg}")
            elif not os.path.isdir(drv_path):
                self.write_log(f"Driver folder not found at {drv_path}")
            else:
                self.run_cmd([vrpathreg, "adddriver", drv_path], cwd=STEAMVR_BIN)
            self.refresh_all_status_async()

        threading.Thread(target=_worker, daemon=True).start()

    def remove_driver_async(self) -> None:
        drv_path = os.path.normpath(self.driver_dir_var.get().strip() or DRIVER_DIR)
        vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")

        def _worker():
            if os.path.exists(vrpathreg):
                self.run_cmd([vrpathreg, "removedriver", drv_path], cwd=STEAMVR_BIN)
            self.refresh_all_status_async()

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_all_status_async(self) -> None:
        drv_path = os.path.normpath(self.driver_dir_var.get().strip() or DRIVER_DIR)

        def _worker():
            py_ok = check_python_installed()
            cv_ok = py_ok and check_pip_package("cv2")
            mp_ok = py_ok and check_pip_package("mediapipe")
            np_ok = py_ok and check_pip_package("numpy")
            drv_ok = check_driver_registered(drv_path)
            multi_ok = check_multi_driver_ready()

            def _apply():
                if not self.root.winfo_exists():
                    return
                self.set_service_ui("python", py_ok)
                self.set_service_ui("cv2", cv_ok)
                self.set_service_ui("mediapipe", mp_ok)
                self.set_service_ui("numpy", np_ok)
                self.set_service_ui("driver", drv_ok)
                self.set_service_ui("multi_drv", multi_ok)
                self.setup_lbl.configure(text=self.setup_status_text())

            try:
                self.root.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def poll_live_status(self) -> None:
        def _worker():
            vr_running = is_steamvr_running()
            phone_ok = is_phone_connected()

            def _apply():
                if not self.root.winfo_exists():
                    return
                self.steam_lbl.configure(
                    text="● SteamVR: Running" if vr_running else "● SteamVR: Not Running",
                    fg=GREEN if vr_running else RED,
                )
                self.phone_lbl.configure(
                    text="● Phone Connected" if phone_ok else "● Phone Not Connected",
                    fg=GREEN if phone_ok else RED,
                )
                self.tracker_lbl.configure(
                    text="● Tracker: Running" if self._tracking else "● Tracker: Stopped",
                    fg=GREEN if self._tracking else MUTED,
                )

            try:
                self.root.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()
        if self.root.winfo_exists():
            self._poll_id = self.root.after(5000, self.poll_live_status)

        row3 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row3.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(row3, text="Phone IP:", bg=BG_PANEL, fg=FG_TEXT).pack(side="left", padx=(0, 6))
        self.phone_ip_var = tk.StringVar()
        tk.Entry(row3, textvariable=self.phone_ip_var, width=18).pack(side="left", padx=(0, 6))
        self.make_button(row3, "Connect Phone", self.connect_phone, bg=BTN_ACCENT, width=14).pack(side="left", padx=(0, 6))
        self.make_button(row3, "Disconnect", self.stop_tracker, bg=BTN_BG, width=11).pack(side="left")

    def refresh_cameras_async(self) -> None:
        def _worker():
            cams = scan_cameras()
            idxs = [int(c.split()[1]) for c in cams if c.startswith("Camera ") and c.split()[1].isdigit()]

            def _apply():
                if not self.root.winfo_exists():
                    return
                self._available_cam_indices = idxs or [0, 1, 2]
                self.camera_combo["values"] = cams
                if self.camera_var.get() not in cams and cams:
                    self.camera_var.set(cams[0])
                self.write_log(f"Detected cameras: {', '.join(cams)}")

            try:
                self.root.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def on_mode_changed(self, _event=None) -> None:
        self._active_mode = self.mode_var.get()
        self.write_log(f"Switched mode -> {self._active_mode}")

    def toggle_show_camera(self) -> None:
        self._show_camera_window = not self._show_camera_window
        self.write_log(f"Camera window: {'ON' if self._show_camera_window else 'OFF'}")
        if self._show_camera_window and not self._tracking:
            self.start_tracker()

    def start_tracker(self) -> None:
        self._active_mode = self.mode_var.get()
        self._show_camera_window = True
        if self._tracking:
            self.write_log(f"Tracker running ({self._active_mode}).")
            return
        self._tracking = True
        threading.Thread(target=self._tracker_loop, daemon=True).start()
        self.write_log(f"Started tracker ({self.camera_var.get()} | {self._active_mode})")

    def stop_tracker(self) -> None:
        self._tracking = False

    def _tracker_loop(self) -> None:
        sel = self.camera_var.get()
        if sel == "All Cameras (Grid)":
            idx = self._available_cam_indices[0] if self._available_cam_indices else 0
            self.write_log(f"The tracker handles one camera; using Camera {idx} instead of the grid.")
        elif sel.startswith("Camera ") and sel.split()[1].isdigit():
            idx = int(sel.split()[1])
        else:
            idx = 0

        source = "phone:" + self.phone_ip_var.get().strip() if sel == "Phone" else str(idx)
        try:
            run_tracker(
                source,
                should_stop=lambda: not self._tracking,
                get_mode=lambda: self._active_mode,
                show_window=lambda: self._show_camera_window,
                log=self.write_log,
            )
        except Exception as exc:
            self.write_log(f"Tracker error: {exc}")
            log_crash(traceback.format_exc())
        finally:
            self._tracking = False
            self.write_log("Tracker stopped.")

    def enable_multi_driver_async(self) -> None:
        def _worker():
            if is_steamvr_running():
                self.write_log("Close SteamVR first so it doesn't overwrite steamvr.vrsettings on exit.")
            remove_virtual_hmd_and_enable_multi_driver(self.write_log)
            self.refresh_all_status_async()

        threading.Thread(target=_worker, daemon=True).start()

    def run_one_time_setup_async(self) -> None:
        if self._busy:
            self.write_log("Setup is already running...")
            return
        if os.path.exists(SETUP_FLAG):
            self.write_log("One-time setup is already complete. Use 'Reset Setup' to run it again.")
            return
        drv_path = os.path.normpath(self.driver_dir_var.get().strip() or DRIVER_DIR)

        def _worker():
            self._busy = True
            try:
                self.write_log("Starting one-time setup...")
                vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")
                driver_ok = False
                if os.path.exists(vrpathreg) and os.path.isdir(drv_path):
                    driver_ok = self.run_cmd([vrpathreg, "adddriver", drv_path], cwd=STEAMVR_BIN)
                else:
                    self.write_log(f"Driver folder or vrpathreg.exe missing ({drv_path}).")

                md_ok = remove_virtual_hmd_and_enable_multi_driver(self.write_log)

                py_ok = check_python_installed()
                if not py_ok:
                    self.write_log("Python not found. Installing via winget...")
                    self.run_cmd(
                        [
                            "winget",
                            "install",
                            "-e",
                            "--id",
                            "Python.Python.3.13",
                            "--scope",
                            "machine",
                            "--silent",
                        ]
                    )
                    py_ok = check_python_installed()

                deps_ok = py_ok and self.run_cmd(
                    [sys.executable, "-m", "pip", "install", "mediapipe", "opencv-contrib-python", "numpy", "pillow"]
                )

                self.refresh_all_status_async()

                if driver_ok and md_ok and deps_ok:
                    with open(SETUP_FLAG, "w", encoding="utf-8") as f:
                        json.dump({"setup_complete": True, "driver_dir": drv_path}, f)
                    self.write_log("One-time setup complete.")
                else:
                    self.write_log("Setup finished with warnings/errors; check the log above.")
            finally:
                self._busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def reset_setup_flag(self) -> None:
        if os.path.exists(SETUP_FLAG):
            os.remove(SETUP_FLAG)
            self.write_log("Setup flag reset.")
        else:
            self.write_log("Setup flag was not set.")
        self.setup_lbl.configure(text=self.setup_status_text())

    def launch_steamvr(self) -> None:
        def _worker():
            if is_steamvr_running():
                self.write_log("SteamVR is already running.")
                return
            vrmonitor = os.path.join(STEAMVR_BIN, "vrmonitor.exe")
            if os.path.exists(vrmonitor):
                subprocess.Popen([vrmonitor], cwd=STEAMVR_BIN)
                self.write_log("Launching SteamVR...")
            else:
                subprocess.Popen(["cmd", "/c", "start", "steam://run/250820"])
                self.write_log("Launching SteamVR via Steam URI...")

        threading.Thread(target=_worker, daemon=True).start()

    def launch_all(self) -> None:
        self.launch_steamvr()
        self.start_tracker()

    def start_decoder(self) -> None:
        if self._decoding:
            self.write_log("Video decoder is already running.")
            return
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            self.write_log("Invalid port number.")
            return
        self._decoding = True
        threading.Thread(target=self._decoder_loop, args=(port,), daemon=True).start()
        self.write_log(f"Started TCP JPEG video decoder on 0.0.0.0:{port}")

    def stop_decoder(self) -> None:
        self._decoding = False
        self.write_log("Stopped video decoder.")

    def _decoder_loop(self, port: int) -> None:
        try:
            import cv2
            import numpy as np
        except Exception as exc:
            self.write_log(f"Decoder requires opencv-python and numpy: {exc}")
            self._decoding = False
            return

        win_name = "camhands Decoded Stream"
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.settimeout(0.5)
        try:
            srv.bind(("0.0.0.0", port))
            srv.listen(1)
        except Exception as exc:
            self.write_log(f"Could not bind port {port}: {exc}")
            self._decoding = False
            return

        while self._decoding:
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except Exception:
                break
            self.write_log(f"Stream client connected from {addr}")
            with conn:
                while self._decoding:
                    hdr = conn.recv(4)
                    if not hdr or len(hdr) < 4:
                        break
                    frame_len = struct.unpack("!I", hdr)[0]
                    if frame_len <= 0 or frame_len > 3_000_000:
                        break
                    buf = bytearray()
                    while len(buf) < frame_len:
                        chunk = conn.recv(frame_len - len(buf))
                        if not chunk:
                            break
                        buf.extend(chunk)
                    if len(buf) != frame_len:
                        break
                    img = cv2.imdecode(np.frombuffer(buf, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        cv2.imshow(win_name, img)
                        if (cv2.waitKey(1) & 0xFF) == ord("q"):
                            self._decoding = False
                            break
        srv.close()
        try:
            cv2.destroyWindow(win_name)
        except Exception:
            pass
        self._decoding = False

    def run_adb_reverse(self) -> None:
        port = self.port_var.get().strip() or str(PHONE_STREAM_PORT)
        self.run_cmd(["adb", "reverse", f"tcp:{port}", f"tcp:{port}"])

    def connect_phone(self) -> None:
        if not self.phone_ip_var.get().strip():
            self.write_log("Type the IP shown on the phone first.")
            return
        if self._tracking:
            self.write_log("Stop the current tracker first, then press Connect Phone.")
            return
        self.camera_var.set("Phone")
        self.start_tracker()

    def check_adb_devices(self) -> None:
        self.run_cmd(["adb", "devices"])

    def open_project_folder(self) -> None:
        os.startfile(work_dir())

    def target_executable_path(self) -> str:
        if getattr(sys, "frozen", False):
            return os.path.abspath(sys.executable)
        return os.path.abspath(__file__)

    def add_desktop_shortcut(self) -> None:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        lnk_path = os.path.join(desktop, "camhands.lnk")
        target = self.target_executable_path()
        args = "" if getattr(sys, "frozen", False) else f'"{target}"'
        exe = target if getattr(sys, "frozen", False) else "pythonw.exe"
        ok = create_windows_shortcut(lnk_path, exe, args, work_dir())
        self.write_log(f"Desktop shortcut {'created' if ok else 'failed'}: {lnk_path}")

    def add_taskbar_shortcut(self) -> None:
        start_menu = os.path.join(
            os.environ.get("APPDATA", os.path.expanduser("~")),
            "Microsoft",
            "Windows",
            "Start Menu",
            "Programs",
            "camhands.lnk",
        )
        target = self.target_executable_path()
        args = "" if getattr(sys, "frozen", False) else f'"{target}"'
        exe = target if getattr(sys, "frozen", False) else "pythonw.exe"
        ok = create_windows_shortcut(start_menu, exe, args, work_dir())
        if ok:
            self.write_log(f"Created shortcut at {start_menu}. Right-click it -> 'Pin to taskbar' for the bottom bar.")
            subprocess.Popen(["explorer", "/select,", start_menu])
        else:
            self.write_log("Failed to create taskbar/Start Menu shortcut.")


if __name__ == "__main__":
    try:
        root = tk.Tk()
        CamHandsApp(root)
        root.mainloop()
    except Exception:
        tb = traceback.format_exc()
        log_crash(tb)
        print(tb)
        input("Press Enter to exit...")