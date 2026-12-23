"""Self-check for the gesture logic, no camera or real mouse needed:  python test_hand_mouse.py"""
import hand_mouse as hm


class FakeMouse:
    FailSafeException = Exception

    def __init__(self):
        self.calls = []

    def size(self):
        return 1000, 800

    def position(self):
        return 500, 400

    def __getattr__(self, name):  # moveTo, dragTo, rightClick, mouseDown, mouseUp, scroll
        return lambda *a, **k: self.calls.append((name, a))

    def names(self):
        return [c[0] for c in self.calls]


def hand(up=(1, 1, 1, 1), pinch=False, gap=None, dy=0.0):
    """Synthetic 21-point hand, palm facing camera (palm length 0.2). pinch puts the thumb tip on the
    index tip; gap puts it that many palm lengths away instead."""
    pts = [(0.5, 0.8), (0.38, 0.72), (0.35, 0.66), (0.33, 0.62), (0.32, 0.58)]  # wrist, thumb
    for extended, x in zip(up, (0.44, 0.5, 0.55, 0.6)):
        joints = [0.54, 0.48, 0.42] if extended else [0.55, 0.6, 0.66]  # pip, dip, tip
        pts += [(x, 0.6)] + [(x, y) for y in joints]
    if pinch or gap is not None:
        pts[4] = (pts[8][0] - (gap or 0) * 0.2, pts[8][1])
    return [(x, y + dy) for x, y in pts]


def frames(t0, n, pts, dt=0.05):
    return [(t0 + i * dt, pts) for i in range(n)]


def run(ctl, seq):
    """seq: list of (time, pts). Returns what the hand was doing each frame."""
    return [ctl.update(p, t) for t, p in seq]


def count(name):
    return mouse.names().count(name)


hm.pyautogui = mouse = FakeMouse()
hm.post_click = lambda x, y, n: mouse.calls.append(("click", (x, y, n)))
ctl = hm.GestureMouse(aspect=1.0)

# Active region corners map to screen corners, and x and y move at the same speed.
x0, y0, x1, y1 = ctl.region()
close = lambda p, q: all(abs(a - b) < 1e-6 for a, b in zip(p, q))
assert close(ctl.to_screen((x0, y0)), (0, 0)) and close(ctl.to_screen((x1, y1)), (1000, 800))
cx, cy = ctl.to_screen((0.5, 0.5))
assert abs((ctl.to_screen((0.6, 0.5))[0] - cx) - (ctl.to_screen((0.5, 0.6))[1] - cy)) < 1e-6

# An open hand moves the cursor, settles, and then stops resending the same position.
assert run(ctl, frames(0.0, 60, hand(), dt=1 / 30))[-1] == "MOVE" and count("moveTo") > 0
mouse.calls.clear()
run(ctl, frames(2.1, 30, hand(), dt=1 / 30))
assert mouse.calls == [], mouse.names()

# Noise: a single glitched frame of pinch, fist or two fingers does nothing at all.
for t, glitch in ((3.0, hand(pinch=True)), (3.3, hand(up=(0, 0, 0, 0))), (3.6, hand(up=(1, 1, 0, 0)))):
    run(ctl, [(t, glitch)] + frames(t + 0.05, 3, hand()))
assert mouse.calls == [] and ctl.pose == "MOVE" and not ctl.paused, mouse.names()

# Noise: a pinch hovering at the threshold (gap 0.24 <-> 0.30, inside the dead band) is one click.
run(ctl, [(4.0 + i * 0.05, hand(gap=0.24 if i % 2 == 0 else 0.30)) for i in range(8)] + frames(4.4, 4, hand()))
assert mouse.names() == ["click"], mouse.names()

# Quick pinch: one click, on release; the cursor holds still while pinched (the palm doesn't move).
mouse.calls.clear()
g = run(ctl, frames(5.0, 4, hand(pinch=True)) + frames(5.2, 4, hand()))
assert "PINCH" in g and g[-1] == "MOVE" and mouse.names() == ["click"], (g, mouse.names())

# Pinch twice on one spot: the second click carries macOS click count 2 (a real double-click).
mouse.calls.clear()
run(ctl, frames(6.0, 3, hand(pinch=True)) + frames(6.15, 3, hand()) +
    frames(6.35, 3, hand(pinch=True)) + frames(6.5, 3, hand()))
assert [c[1][2] for c in mouse.calls] == [1, 2] and ctl.flash_text == "Double-clicked", mouse.calls
run(ctl, frames(8.0, 3, hand(pinch=True)) + frames(8.15, 3, hand()))  # later on: a fresh single click
assert [c[1][2] for c in mouse.calls] == [1, 2, 1], mouse.calls

# Pinch and move: press, drag events, release on opening the pinch; no click.
mouse.calls.clear()
g = run(ctl, frames(10.0, 3, hand(pinch=True)) +
        [(10.15 + i * 0.05, hand(pinch=True, dy=-0.02 * (i + 1))) for i in range(6)] +
        frames(10.45, 4, hand(dy=-0.12)))
assert "DRAG" in g and mouse.names()[0] == "mouseDown" and "dragTo" in mouse.names(), mouse.names()
assert count("mouseUp") == 1 and count("click") == 0 and count("rightClick") == 0, mouse.names()

# A hand that drifts a little during a quick pinch still clicks instead of dragging.
mouse.calls.clear()
run(ctl, frames(11.0, 4, hand()) + [(11.2 + i * 0.05, hand(pinch=True, dy=0.014 * i)) for i in range(5)] +
    frames(11.45, 4, hand(dy=0.056)))
assert count("click") == 1 and count("mouseDown") == 0, mouse.names()

# Pinch and hold still: one right click, and opening the pinch afterwards doesn't left-click.
mouse.calls.clear()
run(ctl, frames(12.0, 4, hand()) + frames(12.2, 20, hand(pinch=True)) + frames(13.2, 4, hand()))
assert count("rightClick") == 1 and count("click") == 0 and count("mouseDown") == 0, mouse.names()

# Two fingers moving up scroll up, and the cursor stays put while scrolling.
mouse.calls.clear()
run(ctl, [(14.0 + i * 0.05, hand(up=(1, 1, 0, 0), dy=-0.01 * i)) for i in range(16)])
steps = [c[1][0] for c in mouse.calls if c[0] == "scroll"]
assert steps and all(s > 0 for s in steps), mouse.calls
assert "moveTo" not in mouse.names()[mouse.names().index("scroll"):], mouse.names()

# Fist held: pauses once (no flicker while held); while paused nothing acts; a second fist resumes.
mouse.calls.clear()
fist = hand(up=(0, 0, 0, 0))
g = run(ctl, frames(16.0, 20, fist))
assert ctl.paused and g.count("FIST") > 0 and g[-1] == "PAUSED", g
assert set(run(ctl, frames(17.0, 4, hand()) + frames(17.2, 6, hand(pinch=True)) + frames(17.5, 4, hand()))) == {"PAUSED"}
assert mouse.calls == [], mouse.names()
run(ctl, frames(18.0, 20, fist))
assert not ctl.paused and run(ctl, frames(19.0, 4, hand()))[-1] == "MOVE"

# Closing a pinch into a fist isn't a click.
mouse.calls.clear()
run(ctl, frames(20.0, 4, hand(pinch=True)) + frames(20.2, 4, fist) + frames(20.4, 4, hand()))
assert count("click") == 0 and not ctl.paused, mouse.names()

# Hand lost mid-drag releases the button; release() on quit is safe to repeat.
mouse.calls.clear()
run(ctl, frames(22.0, 3, hand(pinch=True)) +
    [(22.15 + i * 0.05, hand(pinch=True, dy=-0.03 * (i + 1))) for i in range(3)] + [(22.4, None), (23.0, None)])
assert "mouseDown" in mouse.names() and mouse.names()[-1] == "mouseUp" and not ctl.dragging, mouse.names()
ctl.release()
assert count("mouseUp") == 1

# Speed: a slow hand moves the cursor a fraction as far; a fast one goes further.
def travel(seconds, x_from=0.4, x_to=0.6, hold=0.0):
    c, n = hm.GestureMouse(aspect=1.0), round(seconds * 30)
    path = [x_from + (x_to - x_from) * i / n for i in range(n + 1)] + [x_to] * round(hold * 30)
    for i, x in enumerate(path):
        c.move(c.to_screen((x, 0.55)), False, i / 30)
    return c.cursor[0] - 500  # the fake pointer starts at x = 500

full = 0.2 / hm.ACTIVE_REGION * 1000
assert 0 < travel(2.0) < 0.5 * full, travel(2.0)
assert travel(0.2, hold=0.3) > 1.5 * travel(2.0, hold=0.3)  # same distance, quicker hand
assert travel(3.0, 0.5, 0.95, hold=2.0) > 490  # slow, then held at the right edge
still = travel(0.1, 0.8, 0.8)
assert still == 0, still  # a hand appearing off to one side doesn't make the cursor jump

print("all gesture checks passed")
