# Hand Mouse

Control your Mac's mouse with hand gestures from the built-in webcam.
OpenCV (camera and preview) + MediaPipe Hand Landmarker (tracking) + pyautogui (mouse).

## Setup

```bash
cd PinchPoint
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Tested on macOS with Python 3.15, mediapipe 1.3.0, opencv-contrib-python 5.1 and pyautogui 0.9.54.
MediaPipe 1.x no longer has the old `mp.solutions.hands` API, so this uses the Tasks `HandLandmarker`.
On first run it downloads the hand model (`hand_landmarker.task`, about 8 MB) next to the script.

## macOS permissions

Grant both to the app you run the script from (Terminal, iTerm, VS Code, PyCharm...), not to Python itself:

1. **Camera**: System Settings > Privacy & Security > Camera. macOS asks on first run. If you click
   Allow, run the script again.
2. **Accessibility**: System Settings > Privacy & Security > Accessibility. Click **+**, add your
   terminal app, and switch it on. Without it the preview works but the cursor won't move or click.
   The script prints a warning at startup if this is missing.

Quit and reopen the terminal app after changing either permission.

## Run

```bash
source .venv/bin/activate
python hand_mouse.py
```

A small PinchPoint window opens at the top right of the screen and stays above other windows. It shows the camera with your hand
traced on it and a pill at the bottom saying what the hand is doing (green dot: tracking, orange: paused).
The cursor follows the middle of your palm (the small circle), so moving your fingers never nudges it.
The bright area inside the corner marks is the active region: your palm at its edges puts the cursor at
the screen edges. With no hand in view, the window shows a guide to the gestures.

While you pinch, a line between thumb and index turns pink as they close. A ring fills while you hold a
still pinch (full ring: right click) or a fist (full ring: pause toggles). Clicks, drops, and pause
changes flash briefly in pink.

One pinch (thumb and index fingertips together) does all the clicking:

| Gesture | Action |
|---|---|
| Move your hand | Move the cursor |
| Pinch, then open | Click |
| Pinch twice | Double-click, for example to open a file in Finder |
| Pinch and move your hand | Drag; open the pinch to drop |
| Pinch and hold still ~0.7 s | Right click |
| Index + middle up (ring and little finger down), move hand up/down | Scroll |
| Fist, hold ~0.6 s | Pause / resume |

A new hand shape has to hold for a moment (80 ms) before it counts, and every finger test has a margin,
so tracking noise doesn't flicker between gestures or fire stray clicks.

**Quit:** click the window's red close button, or click the window and press **Q** or **Esc**. Ctrl+C in the
terminal works too. However the app ends, even if it's killed, any held mouse button is released and the
camera is freed.

**Emergency stop:** push the real trackpad pointer into any screen corner (pyautogui's fail-safe).

### Tips

- Palm facing the camera, about an arm's length away, in decent light.
- Keep your hand open between gestures and let the thumb rest away from the index finger.
- Make pinches deliberate: fingertips touching, then clearly apart.
- The cursor holds still during a pinch, so the click lands where the pinch started.

## Tuning

All settings are in the `CONFIG` block at the top of `hand_mouse.py`:

| Setting | Effect |
|---|---|
| `ACTIVE_REGION` | Share of the camera's width that spans the screen. Bigger = slower cursor (default 0.85) |
| `SENSITIVITY` | Speed multiplier. Below 1 is slower, but the screen edges become hard to reach |
| `SMOOTHING` | Steadiness of small movements: 0 = raw, 0.95 = very steady. Big moves stay quick either way |
| `PINCH_THRESHOLD` / `PINCH_RELEASE` | Pinch start/end gap, as a fraction of palm length (so it works at any distance) |
| `GESTURE_DEBOUNCE` | How long a new hand shape must hold before it counts. Raise it if gestures still flicker |
| `DRAG_DISTANCE` | How far (in points) the hand must move while pinched to start a drag |
| `RIGHT_CLICK_HOLD` | How long to hold a still pinch for a right click |
| `CLICK_COOLDOWN` | Minimum time between clicks |
| `DOUBLE_CLICK_TIME` | Two pinches within this many seconds, on the same spot, make a double-click |
| `SCROLL_SPEED` | Scroll steps per frame height of hand travel; make it negative to invert |
| `FIST_DEBOUNCE` | How long a fist must be held to toggle pause |
| `CAMERA_INDEX` | Use another camera (for example, an iPhone Continuity Camera) |

## Troubleshooting

- **"could not read from camera"**: another app holds the camera, or the Camera permission is off.
- **Cursor doesn't move**: Accessibility permission (see above), then restart the terminal app.
- **Clicks miss or fire too easily**: lower or raise `PINCH_THRESHOLD`. Keep `PINCH_RELEASE` about 0.1 above it.
- MediaPipe prints INFO and warning lines at startup. They're harmless.

## Self-check

`python test_hand_mouse.py` runs the gesture logic against synthetic hands with a fake mouse. It needs no camera
and doesn't move your cursor.
