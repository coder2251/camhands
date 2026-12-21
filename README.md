# camhands
hi
A camera-based hand tracker for SteamVR using Python, MediaPipe, OpenCV, and a custom SteamVR driver (`driver_camhands.dll`). It reads your hands from a camera feed and sends controller and gesture data over UDP (`127.0.0.1:27015`) to SteamVR.

## What's in this repo
- `driver_camhands.dll` & `driver.vrdrivermanifest` (placed in `C:\CamHandsDriver` or your driver folder) — the SteamVR driver
- `tracker_app.py` — tracks both hands with MediaPipe and sends UDP packets to SteamVR
- `hand_landmarker.task` — downloaded automatically on first run if missing

- ## Things you need before setting up
- `Mediapipe hands`
- `Python 3.13`
- `Steamvr`
- Get a app to stream Steamvr onto your phone Such as `Alvr` or `Ivry`

## Setup

1. Put your driver files in `C:\CamHandsDriver` (with `driver.vrdrivermanifest` in the root folder and `driver_camhands.dll` in `bin\win64`).
2. Register the driver in `cmd` from SteamVR's `bin\win64` folder:
`vrpathreg.exe adddriver "C:\CamHandsDriver"`
3. Install the Python packages:
`winget install -e --id Python.Python.3.13 --scope machine` 
`pip install opencv-python mediapipe numpy`
5. Start your camera feed (like a webcam or phone camera) and open **SteamVR**.
6. Run the tracker:
`python tracker_app.py`
Type your camera index when asked (default is `1`) and press Enter.

## Controls & Gestures

In `controller` mode (with gesture clicks on):
- **Index pinch** (or **index curl** with `1`) -> `trigger` / `trigger_click`
- **Middle, ring, and pinky curl** (or **all fingers curl** with `2`) -> `grip` / `grip_click`
- **Middle finger pinch** -> `btn_a`
- **Ring finger pinch** -> `btn_b`
- **Pinky pinch** -> `btn_stick_click`
- **Pinky out, other fingers curled** -> `btn_menu`
- **Palm X/Y position** -> virtual thumbstick (`3` to toggle)

### Hotkeys / Window Buttons
- `m` — switch between `controller` and `hand_tracking` mode
- `1` — switch trigger between `index_pinch` and `index_curl`
- `2` — switch grip between `middle_ring_pinky` and `all_fingers_curl`
- `3` — toggle thumbstick from palm movement
- `4` — toggle gesture button clicks
- `q` — quit

- ### THIS IS EXPERMENTAL NOT FULLY DONE BUT STILL SOMEWHAT WORKS V1.0


### Things coming soon

- `.apk for android`
- `.exe for windows`
