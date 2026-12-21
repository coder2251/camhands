# Camhands

A camera-based hand tracker for SteamVR using Python, MediaPipe, OpenCV, and a custom SteamVR driver (`driver_camhands.dll`). It reads your hands from a camera feed and sends controller and gesture data over UDP (`127.0.0.1:27015`) to SteamVR.

> **Experimental (v2 / GUI-integrated):** Multi-driver coexistence is enabled without forcing a virtual HMD (`driver_null` / `forcedDriver: "null"` overrides are removed so ALVR and Camhands can run together).

# What's in this repo

- `launcher.py` — centralized GUI integrating the tracker engine, multi-camera scanning (`All Cameras (Grid)`), mode switching, driver registration, TCP JPEG stream decoder (`port 9001`), and shortcuts
- `tracker_app.py` — standalone hand-tracking script (legacy/CLI reference; logic is also integrated into `launcher.py`)
- `driver_camhands.dll` & `driver.vrdrivermanifest` — the SteamVR driver (standardized to `C:\CamHandsDriver`)
- `hand_landmarker.task` — downloaded automatically on first run if missing

# Things you need before setting up

- **Windows PC** with **SteamVR** installed
- **Python 3.13** (or use **One-Time Setup** in `launcher.py` via `winget` and `pip`)
- **Packages:** `opencv-python`, `mediapipe`, `numpy`
- **VR headset streaming:** **ALVR** (recommended with multi-driver coexistence) or **iVRy**
- **Camera feed (optional two-phone setup):** **iVCam** (or a USB/LAN webcam) on a secondary phone for the camera feed, paired with **PhoneVR / ALVR** on your headset phone

# Setup

## 1. Driver layout
Place your driver files in `C:\CamHandsDriver`:
- `C:\CamHandsDriver\driver.vrdrivermanifest`
- `C:\CamHandsDriver\bin\win64\driver_camhands.dll`

## 2. GUI setup (recommended)
1. Close **SteamVR** so it does not overwrite config files on exit.
2. Run `python launcher.py`.
3. Click **One-Time Setup** (or **Add Driver (C:)** and **Multi-Driver Only**) to enable `activateMultipleDrivers` without virtual HMD overrides and register `C:\CamHandsDriver`.
4. Click **Scan** to pick a camera from the dropdown (or `All Cameras (Grid)`), select a **Mode**, and click **Start Tracker** / **Show Camera**.

## 3. Manual CLI setup (alternative)
1. Register the driver from SteamVR's `bin\win64` folder: `vrpathreg.exe adddriver "C:\CamHandsDriver"`
2. Install Python 3.13 and dependencies: `winget install -e --id Python.Python.3.13 --scope machine` and `pip install opencv-python mediapipe numpy`
3. Start your camera feed and **SteamVR**, then run: `python tracker_app.py`

## 4. Phone camera + ALVR notes
- Keep your local LAN IP (`192.168.x.x`, `10.x.x.x`, or `172.16.x.x`–`172.31.x.x`) private when sharing screenshots or recordings.
- For **ADB reverse** on TCP port `9001`, use the **Video Decoder** tab in `launcher.py` or run `adb reverse tcp:9001 tcp:9001`.

# Controls & Gestures

In `controller` mode (with gesture clicks on):
- **Index pinch** (or **index curl** with `1`) -> `trigger` / `trigger_click`
- **Middle, ring, and pinky curl** (or **all fingers curl** with `2`) -> `grip` / `grip_click`
- **Middle finger pinch** -> `btn_a`
- **Ring finger pinch** -> `btn_b`
- **Pinky pinch** -> `btn_stick_click`
- **Pinky out, other fingers curled** -> `btn_menu`
- **Palm X/Y position** -> virtual thumbstick (`3` to toggle)

## Hotkeys / Window Buttons
- `m` — switch between `controller` and `hand_tracking` mode
- `1` — switch trigger between `index_pinch` and `index_curl`
- `2` — switch grip between `middle_ring_pinky` and `all_fingers_curl`
- `3` — toggle thumbstick from palm movement
- `4` — toggle gesture button clicks
- `q` — quit

# Things coming soon (V2.0)

- `.apk` for Android (camera + IMU streaming)
- `.exe` for Windows and Linux 
- `apk` for Android but actually runs locally without help from steamvr