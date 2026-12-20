import json
import os
import socket
import struct
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import scrolledtext, ttk

STEAMVR_BIN = r"C:\Program Files (x86)\Steam\steamapps\common\SteamVR\bin\win64"
STEAM_CONFIG_DIR = r"C:\Program Files (x86)\Steam\config"
STEAMVR_SETTINGS = os.path.join(STEAM_CONFIG_DIR, "steamvr.vrsettings")
DRIVER_DIR = r"C:\CamHandsDriver"
PHONE_STREAM_PORT = 9001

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


def bundle_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def work_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BUNDLED_TRACKER = os.path.join(bundle_dir(), "tracker_app.py")
INSTALLED_TRACKER = os.path.join(work_dir(), "tracker_app.py")
SETUP_FLAG = os.path.join(work_dir(), ".camhands_setup_complete.json")


def scan_cameras(max_index: int = 5):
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
    return found if found else ["Camera 0", "Camera 1", "Camera 2"]


def is_steamvr_running() -> bool:
    try:
        proc = subprocess.run(
            "tasklist /FO CSV /NH",
            shell=True,
            capture_output=True,
            text=True,
            timeout=3,
        )
        out = proc.stdout.lower()
        return '"vrmonitor.exe"' in out or '"vrserver.exe"' in out
    except Exception:
        return False


def is_phone_connected() -> bool:
    try:
        adb_proc = subprocess.run(
            "adb devices",
            shell=True,
            capture_output=True,
            text=True,
            timeout=2,
        )
        for line in adb_proc.stdout.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                return True
    except Exception:
        pass

    try:
        with socket.create_connection(("127.0.0.1", PHONE_STREAM_PORT), timeout=0.25):
            return True
    except Exception:
        return False


def check_python_installed() -> bool:
    try:
        proc = subprocess.run("python --version", shell=True, capture_output=True, text=True, timeout=3)
        return proc.returncode == 0
    except Exception:
        return False


def check_pip_package(pkg_name: str) -> bool:
    try:
        proc = subprocess.run(
            f'python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec(\'{pkg_name}\') else 1)"',
            shell=True,
            capture_output=True,
            text=True,
            timeout=4,
        )
        return proc.returncode == 0
    except Exception:
        return False


def check_driver_registered() -> bool:
    vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")
    if not os.path.exists(vrpathreg):
        return False
    try:
        proc = subprocess.run(f'"{vrpathreg}"', shell=True, cwd=STEAMVR_BIN, capture_output=True, text=True, timeout=3)
        out = (proc.stdout + proc.stderr).lower()
        return "camhands" in out or os.path.normpath(DRIVER_DIR).lower() in out
    except Exception:
        return False


def check_virtual_hmd_ready() -> bool:
    if not os.path.exists(STEAMVR_SETTINGS):
        return False
    try:
        with open(STEAMVR_SETTINGS, "r", encoding="utf-8") as f:
            data = json.load(f)
        svr = data.get("steamvr", {})
        dnull = data.get("driver_null", {})
        return (
            bool(svr.get("activateMultipleDrivers"))
            and svr.get("forcedDriver") == "null"
            and bool(dnull.get("enable"))
        )
    except Exception:
        return False


def apply_virtual_hmd_and_controllers(log_fn) -> bool:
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
        steamvr_sec["forcedDriver"] = "null"
        steamvr_sec["requireHmd"] = False

        null_sec = data.setdefault("driver_null", {})
        null_sec["enable"] = True
        null_sec.setdefault("serialNumber", "CamHands Null HMD")
        null_sec.setdefault("modelNumber", "CamHands Null HMD")
        null_sec.setdefault("windowX", 100)
        null_sec.setdefault("windowY", 100)
        null_sec.setdefault("windowWidth", 1280)
        null_sec.setdefault("windowHeight", 720)
        null_sec.setdefault("renderWidth", 1280)
        null_sec.setdefault("renderHeight", 720)
        null_sec.setdefault("secondsFromVsyncToPhotons", 0.01111111)
        null_sec.setdefault("displayFrequency", 60.0)

        with open(STEAMVR_SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=3)

        log_fn("Configured steamvr.vrsettings for Virtual HMD + multiple drivers.")
        return True
    except Exception as exc:
        log_fn(f"Failed to update steamvr.vrsettings: {exc}")
        return False


def create_windows_shortcut(shortcut_path: str, target_path: str, args: str = "", working_dir: str = "") -> bool:
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{shortcut_path.replace(chr(39), chr(39)*2)}'); "
        f"$s.TargetPath = '{target_path.replace(chr(39), chr(39)*2)}'; "
        f"$s.Arguments = '{args.replace(chr(39), chr(39)*2)}'; "
        f"$s.WorkingDirectory = '{working_dir.replace(chr(39), chr(39)*2)}'; "
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=8,
    )
    return proc.returncode == 0


class CamHandsApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("camhands")
        self.root.geometry("780x540")
        self.root.configure(bg=BG_MAIN)

        self._busy = False
        self._decoding = False
        self._decode_thread = None
        self.nav_buttons = {}
        self.pages = {}

        # Left Sidebar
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

        # Bottom sidebar live status badges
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
        self.refresh_all_status_async()
        self.refresh_cameras_async()
        self.poll_live_status()

    def show_page(self, key: str):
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

    def build_launcher_page(self, parent):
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
        services = ["python", "cv2", "mediapipe", "numpy", "driver", "virt_hmd"]
        labels = {
            "python": "Python",
            "cv2": "opencv",
            "mediapipe": "mediapipe",
            "numpy": "numpy",
            "driver": "Driver",
            "virt_hmd": "Virtual HMD",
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

        row1 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row1.pack(fill="x", padx=10, pady=(10, 6))

        self.make_button(row1, "One-Time Setup", self.run_one_time_setup_async, bg=BTN_ACCENT, width=16).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Force Virtual HMD", self.force_virtual_hmd_async, bg=BTN_BG, width=17).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Launch SteamVR", self.launch_steamvr, bg=BTN_BG, width=15).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row1, "Reset Setup", self.reset_setup_flag, bg=BTN_BG, width=12).pack(side="left")

        row2 = tk.Frame(ctrl_card, bg=BG_PANEL)
        row2.pack(fill="x", padx=10, pady=(0, 10))

        tk.Label(
            row2,
            text="Camera:",
            font=("Segoe UI", 9, "bold"),
            bg=BG_PANEL,
            fg=FG_TEXT,
        ).pack(side="left", padx=(0, 6))

        self.camera_var = tk.StringVar(value="Camera 0")
        self.camera_combo = ttk.Combobox(
            row2,
            textvariable=self.camera_var,
            values=["Camera 0", "Camera 1", "Camera 2"],
            state="readonly",
            width=12,
        )
        self.camera_combo.pack(side="left", padx=(0, 6))

        self.make_button(row2, "Scan", self.refresh_cameras_async, bg=BTN_BG, width=7).pack(side="left", padx=(0, 6))
        self.make_button(row2, "Run Tracker", self.run_tracker_from_dropdown, bg=BTN_ACCENT, width=15).pack(
            side="left", padx=(0, 6)
        )
        self.make_button(row2, "SteamVR + Tracker", self.launch_all, bg=BTN_BG, width=16).pack(side="left")

    def build_video_page(self, parent):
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
        self.port_var = tk.StringVar(value=str(PHONE_STREAM_PORT))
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

    def build_shortcuts_page(self, parent):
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

    def build_opensource_page(self, parent):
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
            "• Non-admin distribution: Ship Start_CamHands.bat + launcher.py + tracker_app.py for users with Smart App Control enabled."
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

    def write_log(self, text: str):
        def _append():
            self.log.configure(state="normal")
            self.log.insert("end", text + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")

        self.root.after(0, _append)

    def run_cmd(self, cmd: str, cwd=None) -> bool:
        self.write_log(f"> {cmd}")
        proc = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True)
        if proc.stdout.strip():
            self.write_log(proc.stdout.strip())
        if proc.stderr.strip():
            self.write_log(proc.stderr.strip())
        return proc.returncode == 0

    def set_service_ui(self, key: str, ok: bool):
        lbl, title = self.service_items[key]
        color = GREEN if ok else RED
        lbl.configure(text=f"● {title}", fg=color)

    def refresh_all_status_async(self):
        def _worker():
            py_ok = check_python_installed()
            cv_ok = py_ok and check_pip_package("cv2")
            mp_ok = py_ok and check_pip_package("mediapipe")
            np_ok = py_ok and check_pip_package("numpy")
            drv_ok = check_driver_registered()
            vhmd_ok = check_virtual_hmd_ready()

            def _apply():
                self.set_service_ui("python", py_ok)
                self.set_service_ui("cv2", cv_ok)
                self.set_service_ui("mediapipe", mp_ok)
                self.set_service_ui("numpy", np_ok)
                self.set_service_ui("driver", drv_ok)
                self.set_service_ui("virt_hmd", vhmd_ok)
                self.setup_lbl.configure(text=self.setup_status_text())

            self.root.after(0, _apply)

        threading.Thread(target=_worker, daemon=True).start()

    def poll_live_status(self):
        def _worker():
            vr_running = is_steamvr_running()
            phone_ok = is_phone_connected()

            def _apply():
                vr_color = GREEN if vr_running else RED
                self.steam_lbl.configure(
                    text="● SteamVR: Running" if vr_running else "● SteamVR: Not Running",
                    fg=vr_color,
                )
                ph_color = GREEN if phone_ok else RED
                self.phone_lbl.configure(
                    text="● Phone Connected" if phone_ok else "● Phone Not Connected",
                    fg=ph_color,
                )

            self.root.after(0, _apply)

        threading.Thread(target=_worker, daemon=True).start()
        self.root.after(2500, self.poll_live_status)

    def refresh_cameras_async(self):
        def _worker():
            cams = scan_cameras()

            def _apply():
                self.camera_combo["values"] = cams
                if self.camera_var.get() not in cams and cams:
                    self.camera_var.set(cams[0])
                self.write_log(f"Detected cameras: {', '.join(cams)}")

            self.root.after(0, _apply)

        threading.Thread(target=_worker, daemon=True).start()

    def selected_camera_index(self) -> str:
        val = self.camera_var.get().strip()
        parts = val.split()
        if len(parts) == 2 and parts[1].isdigit():
            return parts[1]
        return "0"

    def extract_tracker_script(self) -> str:
        if os.path.exists(BUNDLED_TRACKER):
            with open(BUNDLED_TRACKER, "rb") as src, open(INSTALLED_TRACKER, "wb") as dst:
                dst.write(src.read())
            self.write_log(f"Installed tracker_app.py -> {INSTALLED_TRACKER}")
            return INSTALLED_TRACKER
        if os.path.exists(INSTALLED_TRACKER):
            return INSTALLED_TRACKER
        return ""

    def force_virtual_hmd_async(self):
        def _worker():
            if is_steamvr_running():
                self.write_log("Close SteamVR first so it doesn't overwrite steamvr.vrsettings on exit.")
            apply_virtual_hmd_and_controllers(self.write_log)
            self.refresh_all_status_async()

        threading.Thread(target=_worker, daemon=True).start()

    def run_one_time_setup_async(self):
        if self._busy:
            self.write_log("Setup is already running...")
            return
        if os.path.exists(SETUP_FLAG):
            self.write_log("One-time setup is already complete. Use 'Reset Setup' to run it again.")
            return

        def _worker():
            self._busy = True
            try:
                self.write_log("Starting one-time setup...")
                script_path = self.extract_tracker_script()
                if not script_path:
                    self.write_log("tracker_app.py was not found in bundle or working folder.")
                    return

                vrpathreg = os.path.join(STEAMVR_BIN, "vrpathreg.exe")
                driver_ok = False
                if os.path.exists(vrpathreg):
                    driver_ok = self.run_cmd(f'"{vrpathreg}" adddriver "{DRIVER_DIR}"', cwd=STEAMVR_BIN)
                else:
                    self.write_log(f"vrpathreg.exe not found at {vrpathreg}")

                vhmd_ok = apply_virtual_hmd_and_controllers(self.write_log)

                py_ok = check_python_installed()
                if not py_ok:
                    self.write_log("Python not found. Installing via winget...")
                    self.run_cmd(
                        "winget install -e --id Python.Python.3.11 --silent "
                        "--accept-package-agreements --accept-source-agreements"
                    )
                    py_ok = check_python_installed()

                deps_ok = False
                if py_ok:
                    deps_ok = self.run_cmd("python -m pip install opencv-python mediapipe numpy")

                self.refresh_all_status_async()

                if driver_ok and vhmd_ok and deps_ok:
                    with open(SETUP_FLAG, "w", encoding="utf-8") as f:
                        json.dump({"setup_complete": True}, f)
                    self.root.after(0, lambda: self.setup_lbl.configure(text=self.setup_status_text()))
                    self.write_log("One-time setup complete.")
                else:
                    self.write_log("Setup finished with warnings/errors; check the log above.")
            finally:
                self._busy = False

        threading.Thread(target=_worker, daemon=True).start()

    def reset_setup_flag(self):
        if os.path.exists(SETUP_FLAG):
            os.remove(SETUP_FLAG)
            self.write_log("Setup flag reset.")
        else:
            self.write_log("Setup flag was not set.")
        self.setup_lbl.configure(text=self.setup_status_text())

    def launch_steamvr(self):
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

    def run_tracker_from_dropdown(self):
        script_path = INSTALLED_TRACKER if os.path.exists(INSTALLED_TRACKER) else self.extract_tracker_script()
        if not script_path or not os.path.exists(script_path):
            self.write_log(f"tracker_app.py not found at: {INSTALLED_TRACKER}")
            return
        cam_idx = self.selected_camera_index()
        subprocess.Popen(
            ["cmd", "/c", "start", "camhands Tracker", "cmd", "/k", "python", "-u", script_path, cam_idx],
            cwd=work_dir(),
        )
        self.write_log(f"Launched tracker_app.py -> {script_path} (Camera {cam_idx})")

    def launch_all(self):
        self.launch_steamvr()
        self.run_tracker_from_dropdown()

    def start_decoder(self):
        if self._decoding:
            self.write_log("Video decoder is already running.")
            return
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            self.write_log("Invalid port number.")
            return

        self._decoding = True
        self._decode_thread = threading.Thread(target=self._decoder_loop, args=(port,), daemon=True)
        self._decode_thread.start()
        self.write_log(f"Started TCP JPEG video decoder on 0.0.0.0:{port}")

    def stop_decoder(self):
        self._decoding = False
        self.write_log("Stopped video decoder.")

    def _decoder_loop(self, port: int):
        try:
            import cv2
            import numpy as np
        except Exception as exc:
            self.write_log(f"Decoder requires opencv-python and numpy: {exc}")
            self._decoding = False
            return

        win_name = "camhands Decoded Stream"
        cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.settimeout(0.5)
        try:
            srv.bind(("0.0.0.0", port))
            srv.listen(1)
        except Exception as exc:
            self.write_log(f"Could not bind port {port}: {exc}")
            self._decoding = False
            cv2.destroyAllWindows()
            return

        while self._decoding:
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                cv2.waitKey(1)
                continue
            except Exception:
                break

            self.write_log(f"Stream client connected from {addr}")
            conn.settimeout(1.0)
            with conn:
                while self._decoding:
                    try:
                        raw_len = self._recv_exact(conn, 4)
                        if not raw_len:
                            break
                        frame_len = struct.unpack("!I", raw_len)[0]
                        if frame_len <= 0 or frame_len > 3_000_000:
                            break
                        payload = self._recv_exact(conn, frame_len)
                        if not payload:
                            break
                        arr = np.frombuffer(payload, dtype=np.uint8)
                        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                        if img is not None:
                            cv2.imshow(win_name, img)
                        if (cv2.waitKey(1) & 0xFF) == ord("q"):
                            self._decoding = False
                            break
                    except socket.timeout:
                        cv2.waitKey(1)
                    except Exception:
                        break

        srv.close()
        cv2.destroyAllWindows()
        self._decoding = False

    @staticmethod
    def _recv_exact(sock: socket.socket, n: int):
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    def run_adb_reverse(self):
        self.run_cmd(f"adb reverse tcp:{PHONE_STREAM_PORT} tcp:{PHONE_STREAM_PORT}")

    def check_adb_devices(self):
        self.run_cmd("adb devices")

    def open_project_folder(self):
        os.startfile(work_dir())

    def target_executable_path(self) -> str:
        if getattr(sys, "frozen", False):
            return os.path.abspath(sys.executable)
        return os.path.abspath(__file__)

    def add_desktop_shortcut(self):
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        lnk_path = os.path.join(desktop, "camhands.lnk")
        target = self.target_executable_path()
        args = "" if getattr(sys, "frozen", False) else f'"{target}"'
        exe = target if getattr(sys, "frozen", False) else "pythonw.exe"
        ok = create_windows_shortcut(lnk_path, exe, args, work_dir())
        self.write_log(f"Desktop shortcut {'created' if ok else 'failed'}: {lnk_path}")

    def add_taskbar_shortcut(self):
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
    root = tk.Tk()
    CamHandsApp(root)
    root.mainloop()