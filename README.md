<div align="center">

# PinchPoint

**Control your Mac's mouse with one hand and the built-in webcam.**

![macOS](https://img.shields.io/badge/platform-macOS-1C1C1E?logo=apple&logoColor=white)
![Python](https://img.shields.io/badge/tested%20on-Python%203.15-3776AB?logo=python&logoColor=white)
![MediaPipe](https://img.shields.io/badge/tracking-MediaPipe-FF375F)

<img src="docs/preview.png" width="720" alt="Four PinchPoint preview states with a traced hand: tracking, pinching, dragging and scrolling">

<sub>The preview window, rendered with a synthetic hand. In use, it shows your camera feed.</sub>

</div>

Point with your palm and pinch to click. PinchPoint tracks your hand with MediaPipe, moves the real macOS
cursor, and shows what it sees in a small floating window. Video is processed on your Mac; the app doesn't
save or send it.

## Gestures

| Gesture | Action |
|---|---|
| Move your hand | Move the cursor |
| Pinch, then open | Click |
| Pinch twice | Double-click |
| Pinch and move | Drag; open the pinch to drop |
| Pinch and hold still (0.7 s) | Right click |
| Index and middle fingers up, move up or down | Scroll |
| Hold a fist (0.6 s) | Pause or resume |

A pinch is the tips of your thumb and index finger touching.

## Quick start

```bash
git clone https://github.com/DesusLove/PinchPoint.git
cd PinchPoint
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python hand_mouse.py
```

The first run downloads the hand-tracking model (about 8 MB).

### macOS permissions

In **System Settings > Privacy & Security**, turn on both of these for the app you run the script from
(Terminal, iTerm, VS Code), then quit and reopen that app:

| Permission | Why |
|---|---|
| **Camera** | To see your hand. macOS asks on the first run. |
| **Accessibility** | To move and click the cursor. Without it, only the preview works. |

### Quitting

Click the preview's red close button, or click the window and press <kbd>Q</kbd> or <kbd>Esc</kbd>.
<kbd>Ctrl</kbd>+<kbd>C</kbd> in the terminal also works.

> [!TIP]
> **Emergency stop:** push the pointer into any screen corner with your trackpad.

## Getting good results

- Face your palm to the camera, about an arm's length away, in decent light.
- Keep your hand open between gestures, with the thumb away from the index finger.
- Make pinches deliberate: fingertips touching, then clearly apart.
- Move slowly to aim and quickly to cross the screen. Holding your palm at the corner marks' edge takes the
  cursor to that edge of the screen.

## How it works

- **Steady pointing.** The cursor follows the middle of your palm and holds still while you pinch, so clicks
  land where the pinch began.
- **Two speeds in one.** A slow hand moves the cursor gently for aiming; a quick sweep crosses the screen.
- **Noise filtering.** A new hand shape must hold for 80 ms before it counts, and each finger test has a margin
  to prevent flicker.
- **Works at any distance.** Pinches are measured relative to the size of your palm.
- **Safe exit.** If your hand leaves the frame or the app quits, any held mouse button is released.

Built with [MediaPipe](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker),
[OpenCV](https://opencv.org) and [PyAutoGUI](https://pyautogui.readthedocs.io).

## Configuration

Settings are in the `CONFIG` block at the top of [`hand_mouse.py`](hand_mouse.py).

<details>
<summary><b>All settings</b></summary>

| Setting | Default | Effect |
|---|---|---|
| `CAMERA_INDEX` | `0` | Which camera to use |
| `CURSOR_SPEED` | `0.35` | Cursor speed while your hand moves slowly. Lower is slower and finer |
| `FAST_HAND` | `1.4` | Hand speed, in screen widths per second, that gets full cursor speed. Higher is calmer |
| `SMOOTHING` | `0.8` | Steadiness of small movements, from 0 (raw) to 0.95 (very steady) |
| `ACTIVE_REGION` | `0.85` | Share of the camera's width that spans the screen |
| `GESTURE_DEBOUNCE` | `0.08` | Seconds a new hand shape must hold. Raise it if gestures flicker |
| `PINCH_THRESHOLD` | `0.25` | Fingertip gap that starts a pinch, as a fraction of palm length |
| `PINCH_RELEASE` | `0.35` | Fingertip gap that ends a pinch. Keep it about 0.1 above the threshold |
| `DRAG_DISTANCE` | `60` | How far the hand must move while pinched to start a drag, in screen points. Raise it if clicks turn into drags |
| `RIGHT_CLICK_HOLD` | `0.7` | Seconds to hold a still pinch for a right click |
| `CLICK_COOLDOWN` | `0.3` | Minimum seconds between a click or drop and the next click |
| `DOUBLE_CLICK_TIME` | `0.6` | Longest gap in seconds between the clicks of a double-click |
| `SCROLL_SPEED` | `60` | Scroll speed. Make it negative to reverse direction |
| `FIST_DEBOUNCE` | `0.6` | Seconds to hold a fist to pause or resume |
| `PREVIEW_WIDTH` | `360` | Preview window width in points |

</details>

## Troubleshooting

| Problem | Fix |
|---|---|
| "could not read from camera" | Close other apps using the camera, and check the Camera permission |
| The cursor doesn't move | Turn on Accessibility, then restart the app you run the script from |
| Clicks fire too easily | Lower `PINCH_THRESHOLD` |
| Clicks get missed | Raise `PINCH_THRESHOLD`, keeping `PINCH_RELEASE` about 0.1 above it |
| INFO and warning lines at startup | Harmless messages from MediaPipe |

## Tests

```bash
python test_hand_mouse.py
```

This checks the gesture logic with synthetic hands and a fake mouse. It needs no camera and won't move your cursor.
