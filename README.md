# camhands

A camera-based hand tracker for SteamVR using Python, MediaPipe, OpenCV, and a custom SteamVR driver (`driver_camhands.dll`). It reads your hands from a camera feed and sends controller/gesture data over UDP (`127.0.0.1:27015`) to SteamVR.

## What's in this repo
- `driver_camhands.dll` & `driver.vrdrivermanifest` (in `C:\CamHandsDriver` / your driver folder) — the SteamVR driver
- `tracker_app.py` — tracks both hands with MediaPipe and sends UDP packets to SteamVR
- `hand_landmarker.task` — downloaded automatically on first run if missing

## Setup

1. Put your driver files in `C:\CamHandsDriver` (with `driver.vrdrivermanifest` in the root folder and `driver_camhands.dll` in `bin\win64`).
2. Register the driver in `cmd` from SteamVR's `bin\win64` folder:
   ```cmd
   vrpathreg.exe adddriver "C:\CamHandsDriver"
