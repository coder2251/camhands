import json
import math
import os
import socket
import sys
import time
import urllib.request
import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision
import numpy as np

UDP_IP = "127.0.0.1"
UDP_PORT = 27015
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)

SETTINGS = {
    "mode": "controller",             # "controller" | "hand_tracking"
    "trigger_from": "index_pinch",    # "index_pinch" | "index_curl"
    "grip_from": "middle_ring_pinky", # "middle_ring_pinky" | "all_fingers_curl"
    "stick_from_palm": True,          # True = palm X/Y drives virtual thumbstick
    "gesture_clicks": True,           # True = gestures click buttons in controller mode
}

MENU_BUTTONS = []


def resource_path(filename: str) -> str:
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, filename)


MODEL_PATH = resource_path("hand_landmarker.task")


def ensure_model():
    if not os.path.exists(MODEL_PATH):
        print("Downloading MediaPipe hand_landmarker.task...")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


def dist_3d(a, b):
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def finger_curl(lm, mcp_idx, tip_idx):
    wrist = lm[0]
    mcp = lm[mcp_idx]
    tip = lm[tip_idx]
    palm_scale = max(dist_3d(wrist, lm[9]), 1e-5)
    tip_to_mcp = dist_3d(tip, mcp) / palm_scale
    curl = 1.0 - ((tip_to_mcp - 0.35) / 0.85)
    return float(np.clip(curl, 0.0, 1.0))


def pinch_amount(lm, tip_idx):
    palm_scale = max(dist_3d(lm[0], lm[9]), 1e-5)
    d = dist_3d(lm[4], lm[tip_idx]) / palm_scale
    pinch = 1.0 - ((d - 0.22) / 0.55)
    return float(np.clip(pinch, 0.0, 1.0))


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
    fingers = {
        "thumb": finger_curl(lm, 2, 4),
        "index": finger_curl(lm, 5, 8),
        "middle": finger_curl(lm, 9, 12),
        "ring": finger_curl(lm, 13, 16),
        "pinky": finger_curl(lm, 17, 20),
    }
    pinches = {
        "index": pinch_amount(lm, 8),
        "middle": pinch_amount(lm, 12),
        "ring": pinch_amount(lm, 16),
        "pinky": pinch_amount(lm, 20),
    }

    raw_trigger = pinches["index"] if SETTINGS["trigger_from"] == "index_pinch" else fingers["index"]
    if SETTINGS["grip_from"] == "all_fingers_curl":
        raw_grip = float(np.mean(list(fingers.values())))
    else:
        raw_grip = float(np.mean([fingers["middle"], fingers["ring"], fingers["pinky"]]))

    palm = lm[9]
    palm_scale = max(dist_3d(lm[0], lm[9]), 1e-4)

    # Approximate 3D positional offset (meters-like scale) relative to center of view
    # Larger palm_scale means hand is closer to camera (smaller z distance)
    approx_depth = float(np.clip(0.85 / palm_scale, 0.2, 2.5))
    pos_x = float((palm.x - 0.5) * approx_depth)
    pos_y = float((0.5 - palm.y) * approx_depth)
    pos_z = float(approx_depth)

    if world_lm and len(world_lm) > 9:
        pos_z = float(round(pos_z + world_lm[9].z, 3))

    if SETTINGS["stick_from_palm"]:
        stick_x = float(np.clip((palm.x - 0.5) * 3.0, -1.0, 1.0))
        stick_y = float(np.clip((0.5 - palm.y) * 3.0, -1.0, 1.0))
    else:
        stick_x, stick_y = 0.0, 0.0

    controller_active = SETTINGS["mode"] == "controller"
    clicks_enabled = controller_active and SETTINGS["gesture_clicks"]

    trigger = float(np.clip(raw_trigger, 0.0, 1.0)) if controller_active else 0.0
    grip = float(np.clip(raw_grip, 0.0, 1.0)) if controller_active else 0.0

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


def open_camera(source: str):
    cap = cv2.VideoCapture(int(source), cv2.CAP_DSHOW) if source.isdigit() else cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera source: {source}")
    return cap


def main():
    ensure_model()
    source = input("Camera source [1]: ").strip() or "1"
    cap = open_camera(source)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    base_options = mp_python.BaseOptions(model_asset_path=MODEL_PATH)
    options = mp_vision.HandLandmarkerOptions(
        base_options=base_options,
        running_mode=mp_vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=0.35,
        min_hand_presence_confidence=0.35,
        min_tracking_confidence=0.35,
    )

    win_name = "CamHands 2-Hand + Controller Mapper"
    cv2.namedWindow(win_name)
    cv2.setMouseCallback(win_name, on_mouse)

    start_ms = int(time.time() * 1000)

    with mp_vision.HandLandmarker.create_from_options(options) as landmarker:
        while True:
            ret, frame = cap.read()
            if not ret:
                time.sleep(0.02)
                continue

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            ts_ms = int(time.time() * 1000) - start_ms
            result = landmarker.detect_for_video(mp_image, ts_ms)

            hands_payload = {
                "left": empty_hand_state(),
                "right": empty_hand_state(),
            }

            if result.hand_landmarks:
                world_list = result.hand_world_landmarks or []
                for idx, lm in enumerate(result.hand_landmarks):
                    label = "right" if idx == 0 else "left"
                    if result.handedness and idx < len(result.handedness) and result.handedness[idx]:
                        handed_name = result.handedness[idx][0].category_name.lower()
                        if handed_name in ("left", "right"):
                            label = handed_name
                    # If both hands map to same label in a rare frame, assign the second to the other slot
                    if hands_payload[label]["detected"]:
                        label = "left" if label == "right" else "right"

                    w_lm = world_list[idx] if idx < len(world_list) else None
                    hand_state = extract_hand_state(lm, w_lm)
                    hands_payload[label] = hand_state
                    draw_hand_green_overlay(frame, lm, label, hand_state["position_m"])

            packet = {
                "ts": round(time.time(), 3),
                "hands_detected": int(hands_payload["left"]["detected"]) + int(hands_payload["right"]["detected"]),
                "settings": dict(SETTINGS),
                "left": hands_payload["left"],
                "right": hands_payload["right"],
            }
            sock.sendto(json.dumps(packet).encode("utf-8"), (UDP_IP, UDP_PORT))

            draw_settings_bar(frame)
            l_state = hands_payload["left"]
            r_state = hands_payload["right"]
            cv2.putText(
                frame,
                f"Hands: {packet['hands_detected']}/2 | L pos:({l_state['position_m']['x']:+.2f},{l_state['position_m']['y']:+.2f},{l_state['position_m']['z']:.2f}) T:{l_state['trigger']:.2f} G:{l_state['grip']:.2f}",
                (10, 58),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.46,
                (0, 255, 0),
                1,
            )
            cv2.putText(
                frame,
                f"R pos:({r_state['position_m']['x']:+.2f},{r_state['position_m']['y']:+.2f},{r_state['position_m']['z']:.2f}) T:{r_state['trigger']:.2f} G:{r_state['grip']:.2f} A:{int(r_state['btn_a'])} B:{int(r_state['btn_b'])}",
                (10, 80),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.46,
                (0, 255, 0),
                1,
            )
            cv2.imshow(win_name, frame)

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

    cap.release()
    cv2.destroyAllWindows()
    sock.close()


if __name__ == "__main__":
    main()