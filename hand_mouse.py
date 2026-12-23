#!/usr/bin/env python3
"""hand_mouse.py - control the macOS mouse with hand gestures from the webcam.

Gestures (one hand, palm facing the camera). The cursor follows the middle of your palm.
  move your hand            move the cursor
  pinch (thumb + index)     click; pinch twice for a double-click
  pinch and move            drag; open the pinch to drop
  pinch and hold still      right click
  two fingers up            scroll: move the hand up or down
  fist (hold)               pause / resume

Close the preview window (or press Q or Esc in it) to quit.
"""

# =============================== CONFIG ===============================
CAMERA_INDEX = 0          # which camera to open (0 = built-in webcam)
CURSOR_SPEED = 0.35       # cursor speed while your hand moves slowly, 0.05 to 1; lower = slower, finer aiming
FAST_HAND = 1.4           # hand speed (screen widths per second) that gets full cursor speed; higher = calmer
SMOOTHING = 0.8           # steadiness of small movements: 0 = raw and jittery, 0.95 = very steady (big moves stay quick)
ACTIVE_REGION = 0.85      # share of the camera's width that spans the screen
GESTURE_DEBOUNCE = 0.08   # seconds a new hand shape must hold before it counts (filters tracking noise)
PINCH_THRESHOLD = 0.25    # a pinch starts when fingertip gap / palm length drops below this
PINCH_RELEASE = 0.35      # a pinch ends when the gap rises above this (the gap stops flicker)
DRAG_DISTANCE = 60        # hand travel (in screen points) while pinched that starts a drag; higher = fewer accidental drags
RIGHT_CLICK_HOLD = 0.7    # seconds to hold a pinch still for a right click
CLICK_COOLDOWN = 0.3      # seconds after a click (or drop) during which no new click can fire
DOUBLE_CLICK_TIME = 0.6   # two pinches this close together count as a double-click (opens files)
SCROLL_SPEED = 60         # scroll steps per full frame height of hand travel (negative inverts)
FIST_DEBOUNCE = 0.6       # seconds a fist must be held to toggle pause/resume
PREVIEW_WIDTH = 360       # preview window width in points
# ======================================================================

import math
import signal
import sys
import time
import urllib.request
from pathlib import Path

try:
    import cv2
    import mediapipe as mp
    import numpy as np
    import pyautogui
    import Quartz
    from mediapipe.tasks.python import BaseOptions, vision
    from PIL import Image, ImageDraw, ImageFont
except ImportError as e:
    sys.exit(f"Missing dependency '{e.name}'. Install with:  pip install -r requirements.txt")

MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/latest/hand_landmarker.task")
MODEL_PATH = Path(__file__).with_name("hand_landmarker.task")
WINDOW = "PinchPoint"

CAMERA_ERROR = (
    f"Error: could not read from camera {CAMERA_INDEX}.\n"
    "  - Make sure no other app (FaceTime, Zoom, Photo Booth) is using it.\n"
    "  - Open System Settings > Privacy & Security > Camera and turn on the app you run\n"
    "    this from (Terminal, iTerm, VS Code...). Restart that app after changing it.\n"
    "  - If macOS just asked for camera access, allow it and run again."
)
ACCESSIBILITY_WARNING = (
    "Warning: Accessibility permission is missing, so the cursor will NOT move or click.\n"
    "  Open System Settings > Privacy & Security > Accessibility, turn on the app you run\n"
    "  this from (Terminal, iTerm, VS Code...), then restart that app.\n"
    "  The preview still runs so you can test gestures."
)


def ensure_model():
    """Download MediaPipe's hand model (~8 MB) on first run."""
    if MODEL_PATH.exists():
        return
    print(f"Downloading hand model to {MODEL_PATH} ...")
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=30) as r:
            data = r.read()
        tmp = MODEL_PATH.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(MODEL_PATH)  # never leave a half-written model behind
    except OSError as e:
        sys.exit(f"Error: could not download the hand model ({e}).\n"
                 f"Download it manually:\n  curl -L -o '{MODEL_PATH}' {MODEL_URL}")


def check_config():
    """Fail fast with a readable message instead of a frozen cursor or a crash later."""
    problems = [msg for ok, msg in (
        (0 < CURSOR_SPEED <= 1, "CURSOR_SPEED must be above 0 and at most 1"),
        (FAST_HAND > 0, "FAST_HAND must be above 0"),
        (0 <= SMOOTHING < 1, "SMOOTHING must be 0 or more and below 1"),
        (ACTIVE_REGION > 0, "ACTIVE_REGION must be above 0"),
        (0 < PINCH_THRESHOLD < PINCH_RELEASE, "PINCH_THRESHOLD must be above 0 and below PINCH_RELEASE"),
        (GESTURE_DEBOUNCE >= 0 and DRAG_DISTANCE > 0, "GESTURE_DEBOUNCE must be 0 or more, DRAG_DISTANCE above 0"),
        (PREVIEW_WIDTH >= 240, "PREVIEW_WIDTH must be at least 240"),
    ) if not ok]
    if problems:
        sys.exit("Config error in hand_mouse.py: " + "; ".join(problems))


def post_click(x, y, count):
    """Left click carrying macOS's click count; count 2 is what makes a double-click open files."""
    for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, count)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def accessibility_trusted():
    """True if macOS lets this process post mouse events."""
    import ctypes
    try:
        lib = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    except OSError:
        return True  # can't check (not macOS?); let pyautogui try
    lib.AXIsProcessTrusted.restype = ctypes.c_bool
    return lib.AXIsProcessTrusted()


class GestureMouse:
    """Turns 21 hand landmarks per frame into mouse actions.

    The cursor follows the middle of the palm, so finger gestures never nudge it. Each frame is
    classified into one hand shape; every test has a dead band, and a new shape must hold for
    GESTURE_DEBOUNCE before it counts, so landmark noise can't flicker gestures or fire clicks.
    """

    def __init__(self, aspect):
        self.aspect = aspect                  # frame width / height, so distances aren't squashed
        self.sw, self.sh = pyautogui.size()
        self.cursor = tuple(pyautogui.position())  # smoothed cursor position (floats)
        self.aim, self.aim_time = self.cursor, -1e9  # smoothed hand position on screen, and when it was updated
        self.last_xy = None                   # last position sent to macOS
        self.pose = self.candidate = "MOVE"  # committed hand shape, and the one trying to replace it
        self.candidate_since = 0.0
        self.pinched, self.fisted, self.up = False, False, [True] * 4  # dead-band state of each test
        self.d_pinch = 9.0                    # thumb-to-index gap in palm lengths, for the preview
        self.pinch_since, self.pinch_start = 0.0, (0.0, 0.0)
        self.dragging = self.right_clicked = False
        self.paused, self.fist_since, self.fist_latched = False, 0.0, False
        self.last_click = -1e9                # any click, drop, or fist: for the cooldown
        self.click_time, self.click_pos, self.click_count = -1e9, (0, 0), 0  # left clicks: for double-clicks
        self.scroll_y, self.scroll_acc = None, 0.0
        self.last_seen = -1e9
        self.flash_text, self.flash_until = "", 0.0  # last action, shown briefly in the preview

    def dist(self, a, b):
        return math.hypot((a[0] - b[0]) * self.aspect, a[1] - b[1])

    def region(self):
        """Frame area (normalized x0, y0, x1, y1) that maps onto the whole screen."""
        rw = ACTIVE_REGION
        rh = min(1.0, rw * self.aspect * self.sh / self.sw)  # screen-shaped, so x and y move at one speed
        cy = 0.55  # a little below center: the fingers above the palm need room in frame
        return 0.5 - rw / 2, cy - rh / 2, 0.5 + rw / 2, cy + rh / 2

    def to_screen(self, p):
        x0, y0, x1, y1 = self.region()
        return (p[0] - x0) / (x1 - x0) * self.sw, (p[1] - y0) / (y1 - y0) * self.sh

    @staticmethod
    def palm_center(pts):
        """Middle of the palm: moves with the hand, not the fingers, so pinching can't nudge the cursor."""
        idx = (0, 5, 9, 13, 17)
        return sum(pts[i][0] for i in idx) / 5, sum(pts[i][1] for i in idx) / 5

    def flash(self, text, now):
        self.flash_text, self.flash_until = text, now + 0.7

    def move(self, target, drag, now):
        """Slow hand: the cursor moves a fraction as far, for aiming. Fast hand: full speed, and it catches up
        with the hand's true position, so the whole screen stays in reach."""
        size = (self.sw, self.sh)
        target = [min(max(t, 0), n - 1) for t, n in zip(target, size)]
        dt = now - self.aim_time
        self.aim_time = now
        if dt > 0.15:  # hand just arrived, or a click, scroll or pause ended: carry on from the pointer, no jump
            self.aim, self.cursor = tuple(target), tuple(pyautogui.position())
        # Adaptive smoothing: jitter and fine aiming get the full SMOOTHING, big moves catch up fast.
        slow = 1 - SMOOTHING
        a = slow + (max(slow, 0.5) - slow) * min(1.0, math.dist(target, self.aim) / (0.08 * self.sw))
        step = [a * (t - p) for t, p in zip(target, self.aim)]
        self.aim = tuple(p + d for p, d in zip(self.aim, step))
        fast = min(1.0, math.hypot(*step) / max(dt, 1e-3) / self.sw / FAST_HAND) ** 2
        gain = CURSOR_SPEED + (1 - CURSOR_SPEED) * fast
        # A hand held at the region's edge pulls the cursor to that screen edge, however slowly it got there.
        self.cursor = tuple(
            min(max(c + gain * d + (0.08 if t in (0, n - 1) else 0.2 * fast ** 2) * (p - c), 0), n - 1)
            for c, d, p, t, n in zip(self.cursor, step, self.aim, target, size))
        x, y = round(self.cursor[0]), round(self.cursor[1])
        if x in (0, self.sw - 1) and y in (0, self.sh - 1):
            x += 1 if x == 0 else -1  # exact corners trip pyautogui's fail-safe; stay 1 px off
        if (x, y) == self.last_xy:
            return  # nothing moved: repeating the event would only disturb hover menus and tooltips
        self.last_xy = (x, y)
        if drag:
            pyautogui.dragTo(x, y, button="left", mouseDownUp=False)  # macOS needs drag events
        else:
            pyautogui.moveTo(x, y)

    def left_click(self, now):
        x, y = pyautogui.position()
        if now - self.click_time <= DOUBLE_CLICK_TIME and math.dist((x, y), self.click_pos) <= 20:
            self.click_count = min(self.click_count + 1, 3)
            x, y = self.click_pos  # same spot as the first click, or macOS won't pair them
        else:
            self.click_count = 1
        post_click(x, y, self.click_count)
        self.click_time, self.click_pos, self.last_click = now, (x, y), now
        self.flash(("Clicked", "Double-clicked", "Triple-clicked")[self.click_count - 1], now)

    def classify(self, pts):
        """This frame's hand shape. Each test has a dead band: values between its limits keep the last answer."""
        to_wrist = [self.dist(p, pts[0]) for p in pts]
        ratio = lambda a, b: to_wrist[a] / (to_wrist[b] or 1e-6)
        self.d_pinch = self.dist(pts[4], pts[8]) / (to_wrist[9] or 1e-6)
        self.pinched = self.d_pinch < (PINCH_RELEASE if self.pinched else PINCH_THRESHOLD)
        curl = max(ratio(tip, mcp) for tip, mcp in ((8, 5), (12, 9), (16, 13), (20, 17)))
        self.fisted = curl < (1.15 if self.fisted else 1.0)  # every fingertip tucked in past its knuckle
        self.up = [ratio(tip, pip) > (0.85 if was_up else 1.0)  # curled only when clearly bent; relaxed stays up
                   for was_up, (tip, pip) in zip(self.up, ((8, 6), (12, 10), (16, 14), (20, 18)))]
        if self.fisted:
            return "FIST"
        if self.pinched:
            return "PINCH"
        return "SCROLL" if self.up == [True, True, False, False] else "MOVE"

    def release(self):
        """Hand gone or quitting: let go of any held button and start fresh."""
        if self.dragging:
            pyautogui.mouseUp(button="left")
        self.dragging, self.pose, self.candidate, self.scroll_y = False, "MOVE", "MOVE", None
        self.pinched, self.fisted, self.up = False, False, [True] * 4

    def switch(self, new, target, now):
        """Commit a new hand shape and finish what the old one was doing."""
        old, self.pose = self.pose, new
        if old == "PINCH":
            if self.dragging:
                pyautogui.mouseUp(button="left")
                self.dragging, self.last_click = False, now
                self.flash("Dropped", now)
            elif (new != "FIST" and not self.right_clicked and not self.paused  # closing into a fist isn't a click
                  and now - self.last_click >= CLICK_COOLDOWN):
                self.left_click(now)
        elif old == "FIST":
            self.last_click = now  # an opening fist can pass through a pinch: don't let it click
        if new == "PINCH":
            self.pinch_since, self.pinch_start, self.right_clicked = now, target, False
        elif new == "FIST":
            self.fist_since, self.fist_latched = now, False
        elif new == "SCROLL":
            self.scroll_y = None

    def update(self, pts, now):
        """pts: 21 normalized (x, y) landmarks of a mirrored frame, or None. Returns what the hand is doing."""
        if pts is None:
            if now - self.last_seen > 0.5:  # hand gone: never leave the button held down
                self.release()
            return "PAUSED" if self.paused else "NO HAND"
        self.last_seen = now

        palm = self.palm_center(pts)
        target = self.to_screen(palm)
        raw = self.classify(pts)
        if raw == self.pose:
            self.candidate = raw
        elif raw != self.candidate:
            self.candidate, self.candidate_since = raw, now
        elif now - self.candidate_since >= GESTURE_DEBOUNCE:
            self.switch(raw, target, now)
        pending = self.candidate != self.pose  # a new shape is forming: hold every action until it's decided

        if self.pose == "FIST":  # hold to toggle once; the fist must open before it can toggle again
            if not pending and not self.fist_latched and now - self.fist_since >= FIST_DEBOUNCE:
                self.paused, self.fist_latched = not self.paused, True
                self.flash("Paused" if self.paused else "Resumed", now)
            return "PAUSED" if self.paused else "FIST"
        if self.paused:
            return "PAUSED"

        if pending:
            return "DRAG" if self.dragging else self.pose

        if self.pose == "PINCH":
            if not self.dragging and not self.right_clicked:
                if math.dist(target, self.pinch_start) > DRAG_DISTANCE:
                    pyautogui.mouseDown(button="left")  # press where the pinch began, then follow the hand
                    self.dragging = True
                elif now - self.pinch_since >= RIGHT_CLICK_HOLD:
                    pyautogui.rightClick()
                    self.right_clicked, self.last_click = True, now
                    self.flash("Right-clicked", now)
            if self.dragging:
                self.move(target, True, now)
                return "DRAG"
            return "PINCH"  # the cursor holds still, so the click lands where the pinch began

        if self.pose == "SCROLL":  # vertical hand motion scrolls; the cursor stays put
            if self.scroll_y is None:
                self.scroll_y, self.scroll_acc = palm[1], 0.0
            y = self.scroll_y + 0.5 * (palm[1] - self.scroll_y)  # light smoothing keeps scrolling responsive
            self.scroll_acc += (self.scroll_y - y) * SCROLL_SPEED  # hand up -> positive -> scroll up
            self.scroll_y = y
            steps = int(self.scroll_acc)
            if steps:
                pyautogui.scroll(steps)
                self.scroll_acc -= steps
            return "SCROLL"

        self.move(target, False, now)
        return "MOVE"


# ------------------------------ Preview window ------------------------------

def rgb(hex_color):
    """'#RRGGBB' -> OpenCV's BGR tuple."""
    return tuple(int(hex_color[i:i + 2], 16) for i in (5, 3, 1))


# macOS dark-mode system colors, so the HUD reads as part of the OS.
WHITE = rgb("#FFFFFF")
GLASS = rgb("#1C1C1E")   # HUD material, laid over blurred video
GREEN = rgb("#30D158")   # tracking
ORANGE = rgb("#FF9F0A")  # paused, fist countdown
GRAY = rgb("#8E8E93")    # no hand
PINK = rgb("#FF375F")    # the pinch: thread, hold ring, action toasts
TRACK = rgb("#C7C7CC")   # unfilled part of a progress ring
FONT_DIR = "/System/Library/Fonts/"

GUIDE = (("Move your hand", "Move the cursor"), ("Pinch", "Click"), ("Pinch twice", "Double-click"),
         ("Pinch and move", "Drag"), ("Pinch and hold", "Right click"), ("Two fingers up", "Scroll"),
         ("Hold a fist", "Pause"))
READOUT = {"MOVE": "Tracking", "PINCH": "Release to click, hold to right-click",
           "DRAG": "Dragging, release to drop", "SCROLL": "Scrolling"}


def retina_scale():
    """Backing scale of the main display (2.0 on Retina), so the HUD renders at native pixels."""
    try:
        from AppKit import NSScreen
        return float(NSScreen.mainScreen().backingScaleFactor())
    except (ImportError, AttributeError):
        return 1.0


def native_window(title):
    """The NSWindow behind an OpenCV window, or None if AppKit isn't available."""
    try:
        from AppKit import NSApp
        return next((w for w in NSApp.windows() if w.title() == title), None)
    except (ImportError, AttributeError):
        return None


def rounded_mask(w, h, r):
    """Anti-aliased rounded-rectangle mask (uint8)."""
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (r, 0), (w - r - 1, h - 1), 255, -1)
    cv2.rectangle(m, (0, r), (w - 1, h - r - 1), 255, -1)
    for cx, cy in ((r, r), (w - r - 1, r), (r, h - r - 1), (w - r - 1, h - r - 1)):
        cv2.circle(m, (cx, cy), r, 255, -1, cv2.LINE_AA)
    return m


class Sprite:
    """A pre-rendered HUD element: a frosted rounded shape plus premultiplied content on top."""

    def __init__(self, w, h, radius, tint, tint_a):
        self.w, self.h = w, h
        self.shape = rounded_mask(w, h, radius)[..., None].astype(np.float32) / 255
        self.tint, self.tint_a = np.array(tint, np.float32), tint_a
        self.rgb = np.zeros((h, w, 3), np.float32)
        self.alpha = np.zeros((h, w, 1), np.float32)

    def ink(self, coverage, color, opacity=1.0):
        a = coverage[..., None].astype(np.float32) / 255 * opacity
        self.rgb = self.rgb * (1 - a) + np.array(color, np.float32) * a
        self.alpha = self.alpha * (1 - a) + a


class Preview:
    """Camera feed with a light heads-up display, rendered at the display's native resolution."""

    def __init__(self, screen_w, aspect):
        self.s = retina_scale()
        self.w = round(PREVIEW_WIDTH * self.s)
        self.h = round(self.w / aspect)
        self.cache = {}
        self.last_text = "Pointing"  # readout shown through brief tracking gaps
        # The first image sets the window's size in points; the 2x frames that follow fill it at
        # full Retina sharpness without growing it.
        cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        cv2.imshow(WINDOW, np.zeros((round(PREVIEW_WIDTH / aspect), PREVIEW_WIDTH, 3), np.uint8))
        cv2.waitKey(1)
        cv2.moveWindow(WINDOW, screen_w - PREVIEW_WIDTH - 20, 60)
        self.nswin = native_window(WINDOW)
        if self.nswin:  # OpenCV's Mac window can't be closed or float; fix both through AppKit
            self.nswin.setReleasedWhenClosed_(False)  # OpenCV still holds it after a close
            self.nswin.setStyleMask_(self.nswin.styleMask() | 2)  # closable: the red button quits
            self.nswin.setLevel_(3)  # floating: stays above the apps you are controlling
            self.nswin.setContentAspectRatio_((aspect, 1))  # resizing can't stretch the video

    def closed(self):
        """True once the red close button was clicked (minimizing doesn't count)."""
        return bool(self.nswin) and not self.nswin.isVisible() and not self.nswin.isMiniaturized()

    def font(self, size, weight="Regular", rounded=False):
        key = ("font", size, weight, rounded)
        if key not in self.cache:
            try:
                f = ImageFont.truetype(FONT_DIR + ("SFNSRounded.ttf" if rounded else "SFNS.ttf"), round(size * self.s))
                f.set_variation_by_name(weight)
            except (OSError, ValueError):
                f = ImageFont.load_default(round(size * self.s))  # no SF Pro: Pillow's bundled font
            self.cache[key] = f
        return self.cache[key]

    @staticmethod
    def text_mask(size, text, font, xy):
        img = Image.new("L", size, 0)
        ImageDraw.Draw(img).text(xy, text, font=font, fill=255, anchor="lm")
        return np.asarray(img)

    def pill(self, text, dot=None, size=12, weight="Medium", rounded=False, tint=GLASS, tint_a=0.6):
        key = ("pill", text, dot, size, weight, rounded, tint, tint_a)
        if key not in self.cache:
            s, f = self.s, self.font(size, weight, rounded)
            h, pad = round((size + 16) * s), round((size - 1) * s)
            lead = round(14 * s) if dot else 0
            w = round(2 * pad + lead + f.getlength(text))
            sp = Sprite(w, h, h // 2, tint, tint_a)
            if dot:
                cov = np.zeros((h, w), np.uint8)
                cv2.circle(cov, (pad + round(3.5 * s), h // 2), round(3.5 * s), 255, -1, cv2.LINE_AA)
                sp.ink(cov, dot)
            sp.ink(self.text_mask((w, h), text, f, (pad + lead, h / 2)), WHITE)
            self.cache[key] = sp
        return self.cache[key]

    def guide(self):
        """Empty-state card: what each gesture does."""
        if "guide" not in self.cache:
            s = self.s
            title_f, key_f, body_f = self.font(15, "Semibold", True), self.font(12, "Medium"), self.font(12)
            pad, row, title_h, foot_h = round(16 * s), round(19 * s), round(28 * s), round(26 * s)
            col = round(max(key_f.getlength(k) for k, _ in GUIDE) + 14 * s)
            w = round(2 * pad + col + max(body_f.getlength(v) for _, v in GUIDE))
            h = 2 * pad + title_h + row * len(GUIDE) + foot_h
            sp = Sprite(w, h, round(14 * s), GLASS, 0.72)
            sp.ink(self.text_mask((w, h), "Show one hand to start", title_f, (pad, pad + 9 * s)), WHITE)
            for i, (gesture, action) in enumerate(GUIDE):
                y = pad + title_h + row * i + row / 2
                sp.ink(self.text_mask((w, h), gesture, key_f, (pad, y)), WHITE)
                sp.ink(self.text_mask((w, h), action, body_f, (pad + col, y)), WHITE, 0.6)
            sp.ink(self.text_mask((w, h), "Close this window to quit", body_f, (pad, h - pad - 7 * s)), WHITE, 0.6)
            self.cache["guide"] = sp
        return self.cache["guide"]

    def blit(self, img, sp, x, y):
        """Frosted-glass composite: blur the video under the shape, tint it, then lay the content on."""
        if x < 0 or y < 0 or x + sp.w > img.shape[1] or y + sp.h > img.shape[0]:
            return  # doesn't fit (PREVIEW_WIDTH set very small): skip it rather than crash
        roi = img[y:y + sp.h, x:x + sp.w]
        small = cv2.resize(roi, (max(1, sp.w // 4), max(1, sp.h // 4)), interpolation=cv2.INTER_AREA)
        glass = cv2.resize(cv2.GaussianBlur(small, (0, 0), 3), (sp.w, sp.h)).astype(np.float32)
        glass = glass * (1 - sp.tint_a) + sp.tint * sp.tint_a
        f = roi.astype(np.float32)
        f += (glass - f) * sp.shape
        roi[:] = (f * (1 - sp.alpha) + sp.rgb).astype(np.uint8)

    def ring(self, img, c, r, t, color):
        r = round(r)
        cv2.circle(img, c, r, TRACK, max(1, round(self.s)), cv2.LINE_AA)
        cv2.ellipse(img, c, (r, r), -90, 0, 360 * min(max(t, 0.0), 1.0), color, max(2, round(3 * self.s)), cv2.LINE_AA)

    def draw_region(self, img, region):
        """Dim everything outside the active region and mark its corners."""
        h, w = img.shape[:2]
        x0, y0 = max(0, round(region[0] * w)), max(0, round(region[1] * h))
        x1, y1 = min(w - 1, round(region[2] * w)), min(h - 1, round(region[3] * h))
        for sl in (np.s_[:y0], np.s_[y1:], np.s_[y0:y1, :x0], np.s_[y0:y1, x1:]):
            img[sl] //= 2
        n, t = round(14 * self.s), max(1, round(2 * self.s))
        for cx, cy, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            cv2.line(img, (cx, cy), (cx + dx * n, cy), WHITE, t, cv2.LINE_AA)
            cv2.line(img, (cx, cy), (cx, cy + dy * n), WHITE, t, cv2.LINE_AA)

    def draw_hand(self, img, pts, ctl, gesture, now):
        s = self.s
        p = [(round(x), round(y)) for x, y in pts]
        mid = lambda a, b: ((p[a][0] + p[b][0]) // 2, (p[a][1] + p[b][1]) // 2)
        thin = max(1, round(1.5 * s))
        bone = GRAY if ctl.paused else WHITE
        for c in vision.HandLandmarksConnections.HAND_CONNECTIONS:
            cv2.line(img, p[c.start], p[c.end], bone, thin, cv2.LINE_AA)
        for i, q in enumerate(p):
            cv2.circle(img, q, round((3 if i in (4, 8, 12, 16, 20) else 2) * s), bone, -1, cv2.LINE_AA)

        if ctl.pose == "FIST" and not ctl.fist_latched:  # fist held: pause/resume countdown
            self.ring(img, p[9], 26 * s, (now - ctl.fist_since) / FIST_DEBOUNCE, ORANGE)
        elif ctl.paused:
            return
        elif ctl.dragging:
            self.ring(img, mid(4, 8), 11 * s, 1, PINK)
            cv2.circle(img, mid(4, 8), round(4 * s), PINK, -1, cv2.LINE_AA)
        elif ctl.pose == "PINCH" and not ctl.right_clicked:  # ring fills up; when full, it right-clicks
            self.ring(img, mid(4, 8), 11 * s, (now - ctl.pinch_since) / RIGHT_CLICK_HOLD, PINK)
        elif gesture == "MOVE":
            near = 2 * PINCH_RELEASE
            if ctl.d_pinch < near:  # the thread tightens and warms up as the fingers close in
                t = min(1.0, (near - ctl.d_pinch) / (near - PINCH_THRESHOLD))
                color = tuple(round(a + (b - a) * t) for a, b in zip(WHITE, PINK))
                cv2.line(img, p[4], p[8], color, max(1, round((1 + 2 * t) * s)), cv2.LINE_AA)
            cx, cy = GestureMouse.palm_center(pts)
            cv2.circle(img, (round(cx), round(cy)), round(7 * s), WHITE, thin, cv2.LINE_AA)  # what steers the cursor

    def readout(self, ctl, gesture):
        if ctl.paused:
            if ctl.pose != "FIST":
                return "Paused. Make a fist to resume"
            return "Paused" if ctl.fist_latched else "Keep holding to resume"
        if gesture == "FIST":
            return "Open your hand" if ctl.fist_latched else "Keep holding to pause"
        if gesture == "PINCH" and ctl.right_clicked:
            return "Right-clicked"
        return READOUT.get(gesture)

    def render(self, frame, pts, ctl, gesture, now):
        s, w, h = self.s, self.w, self.h
        img = cv2.resize(frame, (w, h))
        if ctl.paused:
            img = cv2.convertScaleAbs(cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR), alpha=0.5)
        else:
            self.draw_region(img, ctl.region())
        if pts:
            self.draw_hand(img, [(x * w, y * h) for x, y in pts], ctl, gesture, now)

        seen = pts is not None or now - ctl.last_seen < 0.5  # ride out single dropped frames
        if now < ctl.flash_until:  # an action just happened
            sp = self.pill(ctl.flash_text, size=13, weight="Semibold", rounded=True, tint=PINK, tint_a=0.9)
        elif ctl.paused or seen:  # one pill: status dot + what the hand is doing
            self.last_text = self.readout(ctl, gesture) or self.last_text
            sp = self.pill(self.last_text, dot=ORANGE if ctl.paused else GREEN, size=13,
                           weight="Semibold", rounded=True)
        else:
            card = self.guide()
            self.blit(img, card, (w - card.w) // 2, (h - card.h) // 2)
            return img
        self.blit(img, sp, (w - sp.w) // 2, h - sp.h - round(10 * s))
        return img


def main():
    check_config()
    pyautogui.PAUSE = 0  # pyautogui sleeps 0.1 s after every call by default
    pyautogui.FAILSAFE = True  # emergency stop: shove the real pointer into a screen corner
    for sig in (signal.SIGTERM, signal.SIGHUP):  # killed or terminal closed: still run cleanup below
        signal.signal(sig, lambda *_: sys.exit(0))
    ensure_model()
    if not accessibility_trusted():
        print(ACCESSIBILITY_WARNING, file=sys.stderr)

    cap = cv2.VideoCapture(CAMERA_INDEX)
    if not cap.isOpened():
        sys.exit(CAMERA_ERROR)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL_PATH)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=1,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.6,
        min_tracking_confidence=0.5,
    )
    ctl = preview = None
    print("Running. To quit, close the PinchPoint window, or click it and press Q or Esc.")
    try:
        with vision.HandLandmarker.create_from_options(options) as landmarker:
            last_frame, ts = time.monotonic(), 0
            while True:
                ok, frame = cap.read()
                now = time.monotonic()
                if not ok:
                    if now - last_frame > 3:
                        sys.exit(CAMERA_ERROR)
                    time.sleep(0.01)  # don't spin a CPU core while the camera recovers
                    continue
                last_frame = now
                frame = cv2.flip(frame, 1)  # mirror: hand moves right -> cursor moves right
                if ctl is None:
                    ctl = GestureMouse(frame.shape[1] / frame.shape[0])
                    preview = Preview(ctl.sw, ctl.aspect)

                ts = max(ts + 1, int(now * 1000))  # VIDEO mode needs strictly increasing timestamps
                rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame), ts)
                pts = [(p.x, p.y) for p in result.hand_landmarks[0]] if result.hand_landmarks else None

                gesture = ctl.update(pts, now)
                cv2.imshow(WINDOW, preview.render(frame, pts, ctl, gesture, now))
                if (cv2.waitKey(1) & 0xFF) in (ord("q"), ord("Q"), 27) or preview.closed():  # 27 = Esc
                    break
    except pyautogui.FailSafeException:
        print("Fail-safe triggered (pointer pushed into a screen corner). Exiting.")
    except KeyboardInterrupt:
        pass
    finally:
        pyautogui.FAILSAFE = False  # the mouseUp below must run even if the pointer sits in a corner
        if ctl:
            ctl.release()
        cap.release()
        cv2.destroyAllWindows()
        cv2.waitKey(1)  # macOS only closes the window after one more event-loop turn


if __name__ == "__main__":
    main()
