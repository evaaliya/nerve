"""Replay of one real laser procedure run as a Rerun recording; five scenes.

    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene eye-moved \\
        --log replay/kept-laser/calm-02.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-eye-moved.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene kill-move \\
        --log replay/kept-laser/kill-move-01.txt \\
        --faults replay/kept-laser/late-faults.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-kill-move.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene shake \\
        --log replay/kept-laser/shake-01.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-shake.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene shake-kill \\
        --log replay/kept-laser/shake-kill-01.txt \\
        --faults replay/kept-laser/shake-kill-01-faults.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-shake-kill.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene shake-blink \\
        --log replay/kept-laser/shake-blink-01.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-shake-blink.rrd

Scene "eye-moved" (calm run 2 of 2026-12-08 02:50): the arm holds the
laser head at the treatment pose; 25 spots are fired one by one; the eye
moves while a spot is being fired; the sink hears it and closes the
shutter a few ms after the move, cutting that spot short; the laser waits
until the eye is steady again and goes on with the next spot.

Scene "kill-move" (kill-move run 1 of 2026-12-08 17:31): relay B is
killed on the signal path; the sink's shutter timer closes the laser when
no word from the eye tracker came for the URGENT deadline; the eye moves
while relay B is dead, so the sink never hears it (the shutter is already
closed); the supervisor restarts relay B and the pattern goes on.

Scene "shake" (shake run 1 of 2026-12-10 02:24): the source's model eye
shakes the whole procedure (tremor, a wandering drift, microsaccades) and
makes one large saccade; the source sends the eye's place every 2 ms and
the sink sets the aim again on every sample, also during a pulse, so the
laser fires during microsaccades and hits; it closes only when the
expected miss is over the 50 um aim limit. The main panel is the retina
as the laser head's scanner sees it, to scale in um: the 25 spot rings
ride on the model eye, each pulse leaves a trail where the beam really
went on the retina, a shot fired during a microsaccade has a blue ring
and its miss, and grey crosses show where an aim without tracking would
have hit. Beside it, as in scenes A and B: the 25 spots seen from the
laser head, the eye turned by the model, and the signal path under it.
Each side also opens alone, full size (scripts/replay_view.py --panel
retina or spots): the retina's visible area has the shape of its panel
on a full screen.

Scene "shake-kill" (shake-kill run 1 of 2026-12-11 00:48): the eye shakes
as in scene "shake"; relay B dies and the QNX shutter timer closes the
laser; the eye makes a large saccade the sink never hears ("sink is
blind" in the legend while relay B is dead); relay B is restarted, the
network goes SAFE, RECOVERING, NORMAL, and the first 3 shots after the
restart carry how far off target they were. The layout is scene
"shake"'s. Its closes for the expected miss are the gaps between the
sink's allowed intervals (lm.held_in_gaps), not placed on the model.

Scene "shake-blink" (shake-blink run 1 of 2026-12-11 22:20): the eye
shakes as in scene "shake" and blinks once. In the view from the laser
head the upper eyelid comes down over the eye in the first third of the
blink, is closed at its middle, and goes up in the last half; the lower
lid rises a little to meet it; the spots under it are hidden. On the retina the eye goes on moving under the lid by the model,
no shot is fired, and the legend says "eye not visible (blink)" in red
for the blink. The pulse that was on when the tracker reported the eye
not visible is cut ("cut by the blink" at its ring) and not fired again;
the first 3 shots after the blink say how far off target they were. The
layout is scene "shake"'s. The blink, the gate close and the cut are
checked against the log first (lm.blink_of). Its two closes for the
expected miss fall in the large saccade; the second one while the
saccade slows down, so they are placed on the model eye where its speed
passes the logged one either way (lm.fast_closes, either_way).

All runs are on the emulated QNX guest (replay/kept-laser/README.md).
Everything drawn comes from the run log (scripts/laser_replay_model.py),
which is checked first; the arm pose is the sink's own model
(scripts/arm-replay-pose.c, mode "treat"), checked against the logged
rest distance (0.01 mm).

Drawing only, not journal data: the spots are drawn on the visible
surface of the eye (they are really on the retina); the eye's move is
drawn as a 3 mm shift sideways that starts at the source's "person-in"
time and takes 20 ms, and a return that takes 20 ms and ends at its
"person-out" time; sizes of spots, beam, indicator, contour and arrow.
Scene "shake", view from the laser head: the eye turns about its centre
by the model's angle (offset / EYE_UM_PER_DEG) times EYE_DRAW_GAIN, and
the screen says so; the beam ends where the aim held then points, turned the same way;
the times of the "eye moving fast" closes, which the sink's lines do not
carry, are placed on the model eye (lm.fast_closes). Scene
"shake-blink": the eyelids, two skin-coloured caps of a sphere a little
larger than the eye, fixed to the head, their edges arcs over the eye,
dark lashes on the upper edge (the blink's start and length are the
source's; the shape and the thirds and halves are drawing). Retina panel: the
ring radius is the 50 um aim limit; a trail is a burn on the retina, so
it rides with the retina, and so does a cross; widths and sizes.
The panel's y axis points up: y is logged negated, because a Rerun 2D
view points y down.

Two timelines. "replay": real time, integer ns of the guest clock, zero
at laser start. "video": screen time, exactly SLOWDOWN times the real
time, for every frame of the take (no other factor, no skip); every frame
is logged on both, and lm.check_one_speed() fails the build otherwise. The
camera does not move.
"""

import argparse
import math
import os
import subprocess
import sys

import numpy as np
import rerun as rr
import rerun.blueprint as rrb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import laser_replay_model as lm  # noqa: E402
import replay_rrd as rp  # noqa: E402

APP_ID = "nerve_laser_replay"
TIMELINE = rp.TIMELINE
VIDEO_TIMELINE = rp.VIDEO_TIMELINE

# Screen time: one slowdown for the whole take, every frame. A 20 ms
# pulse takes 0.3 s on screen; the waits run at the same speed.
SLOWDOWN = 15
# Before laser start the arm is already at rest (checked against the
# track); the take starts this much real time before laser start.
LEAD_NS = 100_000_000
# And ends this much real time after laser done.
TAIL_NS = 150_000_000
# The clock is logged every FRAME_NS of real time and at every event.
FRAME_NS = 500_000

# Drawing.
CLOSEUP_WIDTH_MM = 64.0
SPOTS_VIEW_DISTANCE_MM = 5.0
SPOTS_VIEW_TILT_DEG = 12.0
# The eye's move as drawn: this far sideways (across the beam,
# horizontal), in MOVE_NS of real time.
EYE_SHIFT_MM = 3.0
MOVE_NS = 20_000_000
# The red flash around the eye when it moves, then a thin red contour
# while it is away.
FLASH_NS = 30_000_000
FLASH_WIDTH_MM = 0.9
CONTOUR_WIDTH_MM = 0.25
CONTOUR_GAP_MM = 0.6
SPOT_RADIUS_MM = 0.12
# Spots sit this far outside the eye's surface so the surface does not hide them.
SPOT_LIFT_MM = 0.03
BEAM_RADIUS_MM = 0.04
# The indicator sits this far below the tool tip on screen.
SHUTTER_BELOW_MM = 3.0
SHUTTER_RADIUS_MM = 0.6
SPOT_WAITING = [120, 122, 130]
SPOT_FIRING = [255, 40, 30]
SPOT_FULL = [196, 92, 24]
SPOT_CUT = [250, 214, 40]
BEAM_COLOR = [255, 40, 30]
ALLOWED_COLOR = [70, 190, 120]
CLOSED_COLOR = [110, 112, 120]
NODE_COLOR = [110, 170, 240]
DEAD_COLOR = [220, 50, 40]
ALERT_COLOR = [255, 45, 35]
STATE_COLOR = {"NORMAL": [70, 190, 120], "SAFE": [230, 120, 40],
               "RECOVERING": [230, 200, 60]}
ROOT = "laser/scene"
# Scene "shake", the eye seen from the laser head: the eye turns by the
# model, angle = the eye's offset on the retina / EYE_UM_PER_DEG
# (src/common/eye_model.h), drawn EYE_DRAW_GAIN times larger so the turn
# can be seen; the retina panel is to scale.
EYE_UM_PER_DEG = 290.0
EYE_DRAW_GAIN = 5
SPOTS_NAME = "the 25 spots, seen from the laser head"
SPOTS_NOTE = "eye rotation drawn %d× larger" % EYE_DRAW_GAIN
# A shot fired while the eye moved: its ring, its label and the contour
# in the view from the laser head.
MOVING_COLOR = [90, 200, 255]
# Scene "shake", that contour: a ring across the spots view's line of
# sight through the eye's front point, inside the view's height.
SPOTS_CONTOUR_MM = 2.0
SPOTS_CONTOUR_WIDTH_MM = 0.06
# Scene "shake", the retina panel (um, the scanner's coordinates).
RETINA = "retina"
# The data frame: every ring and cross of the take, plus this.
RETINA_MARGIN_UM = 100.0
# The retina view's area between the caption and the clock, px, measured
# on screenshots of the viewer full screen on a 1440x900 pt screen
# (2880x1800 px): "full" opened alone (scripts/replay_view.py --panel
# retina), "both" beside the spots view and the signal path. Each
# layout's visible area has its view's shape, so the view is filled.
RETINA_PANEL_PX = {"full": (2880, 1016), "both": (1726, 1016)}
# Scene C's rows: the caption (two lines), the panels, the clock.
CAPTION_ROWS_C = [3.3, 12, 1.8]
# Text in a 2D view keeps its size in pixels, so the room for the axis
# labels and the legend is set in pixels of the view and turned into um
# by its scale (retina_layout). The axis labels, the legend and the speed
# line are logged once per layout, under RETINA/<layout>; each layout's
# view leaves out the other one's.
AXIS_LEFT_PX = 150
AXIS_BOTTOM_PX = 160
TICK_LABEL_PX = 70
TICK_LABEL_DOWN_PX = 20
AXIS_TITLE_DOWN_PX = 90
TICK_PX = 12
# A label's box starts a little above its point.
Y_TITLE_DOWN_PX = 14
LEGEND_GAP_PX = 50
LEGEND_TOP_PX = 40
LEGEND_STEP_PX = 72
LEGEND_SYMBOL_PX = 60
LEGEND_TEXT_PX = 720
LEGEND_RIGHT_PX = 40
LEGEND_PX = LEGEND_GAP_PX + LEGEND_SYMBOL_PX + LEGEND_TEXT_PX + LEGEND_RIGHT_PX
# Trails in screen points: in um, many very short segments stall the
# viewer's renderer in the large panel.
TRAIL_PT = 1.5
RING_LINE_UM = 8.0
CROSS_HALF_UM = 22.0
CROSS_COLOR = [190, 192, 200, 110]
SPEED_COLOR = [150, 200, 255]
AXIS_COLOR = [90, 94, 104]
TICK_UM = 500
# The legend right of the frame; its labels are centred on their points
# and drawn below them: the text points sit this much higher.
LEGEND_TEXT_UP_PX = 30


# Scenes with the retina panel and the eye turned by the model.
SHAKE_SCENES = ("shake", "shake-kill", "shake-blink")
# Scene shake-blink, the eyelids in the view from the laser head: caps of
# a sphere LID_GAP_MM larger than the eye about its centre, fixed to the
# head (the eye turns under them). A point of the cap is given by its
# angle about the eye's horizontal axis, from the front of the eye up
# (theta), and its angle out of that turn toward the side (phi, up to
# LID_SIDE_DEG). A line theta = const is a great circle through the
# corners of the eye: seen from the front, an arc. The upper lid covers
# theta above its edge, the lower lid theta below its edge. The upper
# edge comes down from LID_UPPER_OPEN_DEG and the lower one rises from
# LID_LOWER_OPEN_DEG; closed, both are at LID_MEET_DEG and the caps
# cover the whole front of the eye. The eye turned by the model (drawn
# 5x) puts the pupil up to about 20 degrees above the front: the open
# upper edge is above that.
LID_GAP_MM = 0.3
LID_SIDE_DEG = 80.0
LID_UPPER_OPEN_DEG = 45.0
LID_LOWER_OPEN_DEG = -35.0
LID_MEET_DEG = -10.0
LID_FAR_DEG = 100.0
LID_COLOR = [206, 150, 124]
LASH_COLOR = [38, 26, 22]
LASH_RADIUS_MM = 0.05
# The legend line while the eye is not visible, where scene shake-kill
# has its "sink is blind" line.
BLINK_TEXT = "eye not visible (blink)"
# One line of a label on the retina, px (measured on the 2880x1800 shots).
LABEL_LINE_PX = 46


def treat_pose(pose_bin):
    """The arm at the treatment pose from the sink's model."""
    out = subprocess.run([pose_bin, "treat"], check=True, stdout=subprocess.PIPE,
                         universal_newlines=True).stdout.split("\n")
    p = out[0].split()
    e = out[1].split()
    if p[0] != "P" or e[0] != "E":
        raise lm.LaserReplayError("arm-replay-pose treat printed %r" % out[:2])
    v = [float(x) for x in p[4:]]
    return {"eye_um": int(p[3]), "joints": [(v[3], v[4]), (v[5], v[6]), (v[7], v[8])],
            "eye_point": (float(e[1]), float(e[2]))}


def video_ns(t):
    """Screen time of real time t (both ns, zero at laser start)."""
    return SLOWDOWN * int(t)


def smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


class Take:
    """The run log, checked, with everything both scenes draw in replay ns
    (zero at laser start)."""

    scene = None
    title = None
    note = "The spots are drawn on the visible surface of the eye."
    # The caption's last line: "Replay of a recorded run ...".
    head = True

    def __init__(self, log, pose):
        lm.check(log)
        self.log = log
        self.zero = log["laser_start_ns"]
        rel = self.rel
        logged_um = int(round(float(log["treat_mm"]) * 1000.0))
        rest_um = log["track"]["um"][-1]
        if abs(pose["eye_um"] - rest_um) > 10 or abs(logged_um - rest_um) > 10:
            raise lm.LaserReplayError(
                "treatment pose: model %d um, track rests at %d um, line says %s mm"
                % (pose["eye_um"], rest_um, log["treat_mm"]))
        if rel(lm.rest_ns(log, rest_um)) > -LEAD_NS:
            raise lm.LaserReplayError("the arm came to rest %.1f ms before laser start, "
                                      "the take starts %.1f ms before"
                                      % (-rel(lm.rest_ns(log, rest_um)) / 1e6, LEAD_NS / 1e6))
        self.pulses = [(n, rel(a), rel(b)) for n, a, b in log["pulses"]]
        self.allowed = [(rel(a), rel(b)) for a, b in log["allowed"]]
        moves = lm.moves_of(log)
        if len(moves) != 1:
            raise lm.LaserReplayError("the eye moved %d times, the replay draws 1" % len(moves))
        (moved, steady), = moves
        self.moved, self.steady = rel(moved), rel(steady)
        if self.steady - self.moved < 2 * MOVE_NS:
            raise lm.LaserReplayError("the eye was away %.1f ms, the drawing needs %.1f"
                                      % ((self.steady - self.moved) / 1e6, 2 * MOVE_NS / 1e6))
        self.states = [(s, rel(t)) for s, t in log["states"] if rel(t) >= -LEAD_NS]
        self.state_before = [s for s, t in log["states"] if rel(t) < -LEAD_NS][-1]
        resumed = log["resumed"]
        self.check_resumed(resumed)
        self.resumed_spot = resumed[0]
        self.resumed = dict((n, a) for n, a, _ in self.pulses)[self.resumed_spot]
        self.done = rel(log["laser_done_ns"])
        self.start, self.end = -LEAD_NS, self.done + TAIL_NS
        if "none while the eye moved" not in log["done"]["text"]:
            raise lm.LaserReplayError("laser done: %s" % log["done"]["text"])
        self.killed = self.restart = None

    def rel(self, ns):
        return int(ns) - self.zero

    def check_resumed(self, resumed):
        if len(resumed) != 1:
            raise lm.LaserReplayError("laser resumed %d times, need 1" % len(resumed))

    @staticmethod
    def check_order(order):
        if [t for _, t in order] != sorted(t for _, t in order):
            raise lm.LaserReplayError("events out of the expected order: %s" % order)

    def shift_mm(self, t):
        """The eye's drawn shift at real time t: out from "moved", back by "steady"."""
        if t < self.moved or t >= self.steady:
            return 0.0
        out = smooth((t - self.moved) / MOVE_NS)
        back = smooth((self.steady - t) / MOVE_NS)
        return EYE_SHIFT_MM * min(out, back)

    def move_frames(self):
        """Real times at which the eye's drawing changes."""
        out = set(range(self.moved, self.moved + MOVE_NS + 1, FRAME_NS))
        out |= set(range(self.steady - MOVE_NS, self.steady + 1, FRAME_NS))
        out |= set(range(self.moved, self.moved + FLASH_NS + 1, 2 * FRAME_NS))
        return sorted(out | {self.start, self.moved + FLASH_NS})

    def done_caption(self):
        d = self.log["done"]
        return ("done: %d spots, %d full, %d cut, none while the eye moved"
                % (d["spots"], d["full"], d["cut"]))

    def standing(self):
        """(from, to, text): a line shown the whole time between from and to."""
        return []

    def events(self):
        """(t, text, level) for the event log, with the network states."""
        ev = [(t, c, "INFO") for t, c in self.captions()]
        ev += [(t, "sink network state %s" % s, "WARN" if s == "SAFE" else "INFO")
               for s, t in self.states]
        return sorted(ev, key=lambda e: e[0])

    def lead_caption(self):
        return (-LEAD_NS, "the arm holds the laser head %s mm from the eye, at rest"
                % self.log["treat_mm"])

    def start_caption(self):
        st = self.log["started"]
        return (0, "laser start: %d spots, %d ms each" % (st["spots"], st["pulse_ms"]))


class EyeMoved(Take):
    """The eye moves while a spot is being fired; the sink closes the
    shutter, waits for the eye to be steady, goes on with the next spot."""

    scene = "eye-moved"
    title = "the eye moved during a pulse (calm run 2, 2026-12-08), no fault injected"

    def __init__(self, log, pose):
        super().__init__(log, pose)
        if len(log["eye_cuts"]) != 1 or log["cut"] != [log["eye_cuts"][0]["spot"]]:
            raise lm.LaserReplayError("need one spot cut by the eye's move, the log has %s "
                                      "(cut %s)" % (log["eye_cuts"], log["cut"]))
        if log["silences"]:
            raise lm.LaserReplayError("a silence closed the shutter: %s" % log["silences"])
        c = log["eye_cuts"][0]
        self.cut_spot, self.exposure_ms = c["spot"], c["exposure_ms"]
        _, a, b = self.pulses[self.cut_spot - 1]
        if not a < self.moved < b:
            raise lm.LaserReplayError("spot %02d (%d-%d) was not being fired when the eye "
                                      "moved (%d)" % (self.cut_spot, a, b, self.moved))
        self.close = b
        if self.resumed_spot != self.cut_spot + 1:
            raise lm.LaserReplayError("resumed at spot %02d after spot %02d was cut"
                                      % (self.resumed_spot, self.cut_spot))
        if self.states:
            raise lm.LaserReplayError("the network state changed during the take: %s"
                                      % self.states)
        self.check_order([("moved", self.moved), ("close", self.close),
                          ("steady", self.steady), ("resumed", self.resumed),
                          ("done", self.done)])

    def captions(self):
        return [
            self.lead_caption(), self.start_caption(),
            (self.moved, "eye moved"),
            (self.close, "shutter closed %s ms after the move (spot %02d cut short)"
             % (self.exposure_ms, self.cut_spot)),
            (self.steady, "eye steady"),
            (self.resumed, "resumed at spot %02d" % self.resumed_spot),
            (self.done, self.done_caption()),
        ]

    def standing(self):
        return [(self.close, self.steady, "waiting for the eye to be steady")]


class RelayB:
    """relay B killed on the signal path and restarted by the supervisor;
    the sink's shutter timer closes the laser when no word from the eye
    tracker came for the URGENT deadline; the eye's move is never heard.
    Scenes kill-move and shake-kill."""

    def setup_relay_b(self, log, faults):
        rel = self.rel
        # relay B is drawn dead from the time read right after the kill
        # (dead by then); the fault mark read just before the kill is the
        # earliest it can have died.
        if log["killed_ns"] is None:
            raise lm.LaserReplayError("no 'laser: killed relay-b at_ms' line")
        self.killed = rel(log["killed_ns"])
        if "kill-relay-b" not in faults:
            raise lm.LaserReplayError("no kill-relay-b fault mark")
        self.kill_after = rel(faults["kill-relay-b"][0])
        self.fault_end = rel(faults["kill-relay-b"][1])
        if not 0 < self.kill_after <= self.killed:
            raise lm.LaserReplayError("fault mark %d ns, kill read %d ns after laser start"
                                      % (self.kill_after, self.killed))
        state, t = lm.restart_ns(log)
        self.restart_state, self.restart = state, rel(t)
        self.silence = lm.silence_close(log)
        self.close = rel(self.silence["close_ns"])
        if log["eye_cuts"]:
            raise lm.LaserReplayError("the eye's move cut a spot: %s" % log["eye_cuts"])
        if not self.killed <= self.close <= self.killed + log["limit_ns"]:
            raise lm.LaserReplayError("the timer closed %.1f ms after the kill"
                                      % ((self.close - self.killed) / 1e6))
        if "no eye movement reached the sink" not in log["done"]["text"]:
            raise lm.LaserReplayError("the eye's move reached the sink: %s"
                                      % log["done"]["text"])
        if self.allowed[1][0] < self.restart:
            raise lm.LaserReplayError("the laser was allowed again before relay B was back")

    def events(self):
        return [(t, "relay B killed: dead by %+.1f ms, killed after %+.1f ms (guest clock "
                 "read before and after the kill, whole ms)"
                 % (self.killed / 1e6, self.kill_after / 1e6), "WARN")
                if (t, text) == (self.killed, "relay B killed") else (t, text, level)
                for t, text, level in super().events()]

    def standing(self):
        return [(self.killed, self.restart, "relay B down: the laser waits for the network")]


class KillMove(RelayB, Take):
    """relay B killed; the shutter timer closes; the eye moves unheard;
    relay B restarted; the pattern goes on."""

    scene = "kill-move"
    title = "relay B killed during the procedure (kill-move run 1, 2026-12-08)"

    def __init__(self, log, pose, faults):
        super().__init__(log, pose)
        self.setup_relay_b(log, faults)
        self.check_order([("kill", self.killed), ("close", self.close), ("moved", self.moved),
                          ("steady", self.steady), ("restart", self.restart),
                          ("resumed", self.resumed), ("done", self.done)])

    def captions(self):
        s = self.silence
        close = ("no word from the eye tracker for %s ms → shutter closed by the QNX timer"
                 % s["age_ms"])
        if s["cut"]:
            close += " (spot %02d cut short)" % s["spot"]
        out = [
            self.lead_caption(), self.start_caption(),
            (self.killed, "relay B killed"),
            (self.close, close),
            (self.moved, "eye moved — the message is lost with relay B "
             "(shutter already closed)"),
            (self.steady, "eye steady again; the shutter stays closed"),
            (self.restart, "relay B restarted by the supervisor; network %s"
             % self.restart_state),
            (self.resumed, "resumed at spot %02d" % self.resumed_spot),
            (self.done, self.done_caption()),
        ]
        out += [(t, "network %s" % st) for st, t in self.states
                if self.killed < t and t != self.restart]
        return sorted(out, key=lambda c: c[0])


class Shake(Take):
    """The eye shakes the whole procedure (tremor, wandering drift,
    microsaccades) and makes one large saccade; the aim follows every eye
    sample, so the laser fires during microsaccades and hits; it closes
    only when the expected miss is over the aim limit."""

    scene = "shake"
    title = "the eye shakes the whole procedure (shake run 1, 2026-12-10), no fault injected"
    # The caption keeps two lines: the line "Replay of a recorded run ..."
    # is in LASER.md, the ×5 note in the spots view's title.
    head = False

    def __init__(self, log, pose):
        # The scene's own conditions first, so a wrong log is refused with
        # the reason, not with the first general check it fails.
        self.scene_checks(log)
        super().__init__(log, pose)
        rel = self.rel
        self.network_checks()
        # lm.check() has compared these with the laser script's lines.
        self.aim = lm.aim_check(log)
        self.moving = [n for n in sorted(self.aim["pulses"]) if self.aim["pulses"][n]["moving"]]
        self.closes = [dict(c, close=rel(c["close_ns"]), open=rel(c["open_ns"]))
                       for c in self.placed_closes(log)]
        model = log["eye_model"]
        self.eye_start = rel(model["start_ns"])
        self.jump_start = rel(model["jump_start_ns"])
        self.jump_end = self.jump_start + model["jump_ns"]
        if self.jump_start != self.moved:
            raise lm.LaserReplayError("the eye model's saccade starts at %d, the eye moved at %d"
                                      % (model["jump_start_ns"], self.moved + self.zero))
        if self.eye_start < self.start:
            raise lm.LaserReplayError("the eye model starts %.1f ms before the take"
                                      % ((self.start - self.eye_start) / 1e6))
        self.cut_spot = None
        self.close = self.moved
        self.check_order([("moved", self.moved), ("saccade end", self.jump_end),
                          ("steady", self.steady), ("resumed", self.resumed),
                          ("done", self.done)])

    def scene_checks(self, log):
        if log.get("shake") is None:
            raise lm.LaserReplayError("scene %s needs the source's shake ('source: eye model "
                                      "shake'); this run has none" % self.scene)
        if not (log["aim_error"] or {}).get("moving_shots"):
            raise lm.LaserReplayError("scene %s needs a moving shot (a full pulse with at "
                                      "least 2 ms of the eye over 1000 um/s); the log has 0"
                                      % self.scene)
        if log["silences"]:
            raise lm.LaserReplayError("scene shake: a silence closed the shutter: %s"
                                      % log["silences"])

    def network_checks(self):
        if self.states:
            raise lm.LaserReplayError("scene shake: the network state changed during the take: "
                                      "%s" % self.states)

    def placed_closes(self, log):
        """The "eye moving fast" closes, placed on the model eye."""
        return lm.fast_closes(log)

    def eye(self, t):
        """The model eye at replay time t, um (x, y)."""
        return lm.eye_at(self.log, t + self.zero)

    def speed(self, t):
        return lm.eye_speed(self.log, t + self.zero)

    def aim_at(self, n, t):
        """The aim of spot n in force at replay time t, um, or None."""
        return lm.aim_held(self.log, n, t + self.zero)

    def closed_fast(self, t):
        """The close for "eye moving fast" holding at replay time t, or None."""
        for c in self.closes:
            if c["close"] <= t < c["open"]:
                return c
        return None

    def shift_mm(self, t):
        # The eye is drawn turning by the model, not shifted sideways.
        return 0.0

    def jump_um(self):
        return int(round(math.hypot(*self.log["eye_model"]["jump_um"])))

    def done_caption(self):
        d = self.log["done"]
        return ("done: %d spots, %d full, %d cut, none during the large saccade"
                % (d["spots"], d["full"], d["cut"]))

    def retina_labels(self):
        """{spot: label} beside a ring on the retina, from its pulse on."""
        return {n: "miss %.1f µm" % self.aim["pulses"][n]["miss"] for n in self.moving}

    def blind(self, t):
        """Scene shake-kill: the sink hears nothing (relay B dead)."""
        return False

    def lid(self, t):
        """Scene shake-blink: how far the eyelid is down, 0..1."""
        return 0.0

    def extra_frames(self):
        """More real times at which the retina and the eye are logged."""
        return set()

    def label_color(self, n):
        """The colour of the label beside ring n on the retina."""
        return MOVING_COLOR if n in self.moving else SPOT_FULL

    def label_at(self, n):
        """Where the label of ring n hangs from, um: between two rows of
        rings, under its own (a label hangs below its point)."""
        x, y = spot_um(self, n)
        return x, y - ring_radius(self) - 5

    def moving_caption(self, n):
        p = self.aim["pulses"][n]
        return ("spot %02d fired while the eye moved %.0f µm/s: miss %.1f µm (limit %d)"
                % (n, p["top_um_s"], p["miss"], self.log["aim_error"]["limit_um"]))

    def captions(self):
        e = self.log["aim_error"]
        sample = "%g" % float(self.log["eye_sample_ms"])
        out = [
            self.lead_caption(),
            (0, "the eye shakes all the time: tremor, drift, microsaccades; eye position every "
             "%s ms; the aim follows every sample" % sample),
            (self.moved, "saccade %d µm in %.0f ms"
             % (self.jump_um(), self.log["eye_model"]["jump_ns"] / 1e6)),
            (self.steady, "eye steady after the saccade"),
            (self.resumed, "resumed at spot %02d" % self.resumed_spot),
            (self.done, "%s · moving shots %d, miss max %s µm · without tracking %s µm"
             % (self.done_caption(), e["moving_shots"], e["moving_um"], e["untracked_um"])),
        ]
        starts = dict((n, a) for n, a, _ in self.pulses)
        out += [(starts[n], self.moving_caption(n)) for n in self.moving]
        out += [(c["close"], "eye too fast: expected miss %s µm over %d, shutter closed"
                 % (c["miss_um"], c["limit_um"])) for c in self.closes]
        return sorted(out, key=lambda c: c[0])

    def standing(self):
        return [(self.moved, self.steady, "waiting for the eye to be steady")]


class ShakeKill(RelayB, Shake):
    """The eye shakes the whole procedure, as in scene shake; relay B dies,
    the QNX shutter timer closes the laser; the eye makes a large saccade
    the sink never hears; relay B is restarted, the network goes SAFE,
    RECOVERING, NORMAL, and the first shots after the restart hit the eye
    where it is now."""

    scene = "shake-kill"
    title = "the eye shakes and relay B dies (shake-kill run 1, 2026-12-11)"
    head = False

    def __init__(self, log, pose, faults):
        self.faults = faults
        super().__init__(log, pose)
        self.setup_relay_b(log, faults)
        if not self.kill_after <= self.close <= self.fault_end:
            raise lm.LaserReplayError("the silence close at %.1f ms is outside the fault mark "
                                      "%.1f..%.1f ms" % (self.close / 1e6, self.kill_after / 1e6,
                                                         self.fault_end / 1e6))
        self.check_order([("kill", self.killed), ("close", self.close), ("moved", self.moved),
                          ("saccade end", self.jump_end), ("steady", self.steady),
                          ("restart", self.restart), ("resumed", self.resumed),
                          ("done", self.done)])
        # No pulse from the silence close to the first new eye sample; the
        # first pulse after it is the pulse the pattern resumed at.
        s = log["after_silence"]
        if s is None:
            raise lm.LaserReplayError("no 'laser: silence close and the first pulse after it' line")
        if self.rel(s["close_ns"]) != self.close:
            raise lm.LaserReplayError("the laser script's silence close %d, the sink's %d"
                                      % (s["close_ns"], self.close + self.zero))
        arrived = self.rel(s["sample_arrived_ns"])
        early = [n for n, a, _ in self.pulses if self.close < a <= arrived]
        if early or s["between"] != 0:
            raise lm.LaserReplayError("pulses %s between the silence close and the first new eye "
                                      "sample (the line says %d)" % (early, s["between"]))
        after = [(n, a) for n, a, _ in self.pulses if a > self.close]
        if not after or self.rel(s["pulse_ns"]) != after[0][1] or \
                after[0][0] != self.resumed_spot or arrived > after[0][1]:
            raise lm.LaserReplayError("the first pulse after the silence close %s, the line says "
                                      "%d, resumed at spot %02d"
                                      % (after[:1], s["pulse_ns"], self.resumed_spot))
        self.after_spots, self.after_miss = lm.after_restart(log, self.aim)
        ends = dict((n, b) for n, _, b in self.pulses)
        self.after_end = ends[self.after_spots[-1]]
        # The holds for the eye moving fast that fell inside the silence
        # close: the shutter was closed already; named in the event log.
        self.silent_holds = [h for h in self.holds if h["in_silence"]]
        for c in self.closes:
            if not any(lm.eye_speed(log, t + self.zero) > lm.MOVING_UM_S
                       for t in range(c["close"] - 2_000_000, c["close"] + 1, lm.AIM_STEP_NS)):
                raise lm.LaserReplayError("the hold before spot %02d at %.1f ms: the model eye "
                                          "was not moving fast" % (c["spot"], c["close"] / 1e6))

    def scene_checks(self, log):
        Shake.scene_checks(self, dict(log, silences=[]))
        if len(log["silences"]) != 1 or log["silences"][0]["by"] != "shutter timer":
            raise lm.LaserReplayError("scene shake-kill needs one silence close by the QNX "
                                      "shutter timer; the log has %s" % log["silences"])
        if log["restarted"] != 1:
            raise lm.LaserReplayError("scene shake-kill needs relay B restarted once "
                                      "('supervisor: restarted relay-b'); the log has %d"
                                      % log["restarted"])
        if log["after_restart_um"] in (None, "none"):
            raise lm.LaserReplayError("scene shake-kill needs the line 'laser: after the restart, "
                                      "first 3 shots off by max …'; this run has none")

    def network_checks(self):
        # The network goes SAFE and back: drawn from the log (log_chain).
        pass

    def check_resumed(self, resumed):
        # Once after the silence, and once after each hold for the eye
        # moving fast that is not inside the silence close.
        holds = [h["spot"] for h in self.log_holds]
        if len(resumed) != len(set(resumed)) or not resumed or \
                sorted(resumed) != sorted(set([resumed[0]] + holds)):
            raise lm.LaserReplayError("laser resumed at spots %s; the holds before spots %s"
                                      % (resumed, holds))

    def placed_closes(self, log):
        """The holds from the sink's allowed intervals (lm.held_in_gaps);
        only those outside the silence close are drawn."""
        self.holds = [dict(h, close=self.rel(h["close_ns"]), open=self.rel(h["open_ns"]))
                      for h in lm.held_in_gaps(log)]
        return [h for h in lm.held_in_gaps(log) if not h["in_silence"]]

    @property
    def log_holds(self):
        return self.log["fast_holds"]

    def blind(self, t):
        """The sink hears nothing from the eye tracker: relay B dead."""
        return self.killed <= t < self.restart

    def retina_labels(self):
        labels = Shake.retina_labels(self)
        for n in self.after_spots:
            labels[n] = "%.1f µm off target" % self.aim["pulses"][n]["miss"]
        return labels

    def captions(self):
        e = self.log["aim_error"]
        sample = "%g" % float(self.log["eye_sample_ms"])
        out = [
            self.lead_caption(),
            (0, "the eye shakes all the time: tremor, drift, microsaccades; eye position every "
             "%s ms; the aim follows every sample" % sample),
            (self.killed, "relay B killed"),
            (self.close, "no word from the eye tracker for %s ms: the QNX timer closed the "
             "shutter" % self.silence["age_ms"]),
            (self.moved, "saccade %d µm while the sink is blind" % self.jump_um()),
            (self.restart, "relay B restarted"),
            (self.after_end, "first shots after the restart: off by max %s µm (limit %d)"
             % (self.log["after_restart_um"], e["limit_um"])),
            (self.done, "%s · moving shots %d, off by max %s µm"
             % (self.done_caption(), e["moving_shots"], e["moving_um"])),
        ]
        starts = dict((n, a) for n, a, _ in self.pulses)
        out += [(starts[n], self.moving_caption(n)) for n in self.moving]
        out += [(c["close"], "eye too fast: expected miss %s µm over %d, shutter closed"
                 % (c["miss_um"], c["limit_um"])) for c in self.closes]
        return sorted(out, key=lambda c: c[0])

    def events(self):
        ev = super().events()
        ev += [(self.restart, "sink: held before spot %02d for the eye moving fast (expected miss "
                "%s µm, %s µm/s) while the shutter was closed for the silence; the line has no "
                "time" % (h["spot"], h["miss_um"], h["um_s"]), "INFO")
               for h in self.silent_holds]
        return sorted(ev, key=lambda e: e[0])


class ShakeBlink(Shake):
    """The eye shakes the whole procedure, as in scene shake, and blinks
    once: the lid hides the eye, the tracker reports it not visible, the
    sink closes the gate (cutting the pulse that was on), waits, and after
    the blink aims at the eye where it is now."""

    scene = "shake-blink"
    title = "the eye shakes and blinks (shake-blink run 1, 2026-12-11), no fault injected"
    head = False

    def __init__(self, log, pose):
        super().__init__(log, pose)
        rel = self.rel
        b = lm.blink_of(log)
        self.blink_info = b
        self.blink_start, self.blink_end = rel(b["start_ns"]), rel(b["end_ns"])
        self.blink_close = rel(b["close_ns"])
        self.blink_cut = b["cut"]
        self.after_spots, self.after_miss = lm.after_blink(log, self.aim)
        ends = dict((n, e) for n, _, e in self.pulses)
        starts = dict((n, a) for n, a, _ in self.pulses)
        self.after_end = ends[self.after_spots[-1]]
        self.blink_resumed = starts[log["resumed"][1]]
        if self.blink_resumed != starts[self.after_spots[0]]:
            raise lm.LaserReplayError("resumed at spot %02d after the blink, the first full pulse "
                                      "after it is spot %02d"
                                      % (log["resumed"][1], self.after_spots[0]))
        if not self.blink_start < self.blink_end <= self.end:
            raise lm.LaserReplayError("the blink %.1f..%.1f ms is not inside the take"
                                      % (self.blink_start / 1e6, self.blink_end / 1e6))
        self.check_order([("steady", self.steady), ("blink", self.blink_start),
                          ("gate close", self.blink_close), ("blink end", self.blink_end),
                          ("resumed", self.blink_resumed), ("done", self.done)])
        for c in self.closes:
            if not self.moved <= c["close"] <= c["open"] <= self.steady:
                raise lm.LaserReplayError("the close before spot %02d at %.1f ms is outside the "
                                          "large saccade's wait" % (c["spot"], c["close"] / 1e6))

    def scene_checks(self, log):
        if log.get("shake") is None or log.get("blink") is None:
            raise lm.LaserReplayError("scene shake-blink needs the source's shake with a blink "
                                      "('source: eye model shake', 'source: eye model blink'); "
                                      "this run has %s" % ("no shake" if log.get("shake") is None
                                                           else "no blink"))
        if not log["not_visible_lines"]:
            raise lm.LaserReplayError("scene shake-blink needs a line 'eye not visible (blink)' "
                                      "from the sink; the log has none")
        if log["after_blink_um"] in (None, "none"):
            raise lm.LaserReplayError("scene shake-blink needs the line 'laser: after the blink, "
                                      "first 3 shots off by max …'; this run has none")
        if log["silences"]:
            raise lm.LaserReplayError("scene shake-blink: a silence closed the shutter: %s"
                                      % log["silences"])
        Shake.scene_checks(self, log)

    def check_resumed(self, resumed):
        # Once after the large saccade, once after the blink.
        if len(resumed) != 2:
            raise lm.LaserReplayError("laser resumed %d times (%s), need 2: after the saccade and "
                                      "after the blink" % (len(resumed), resumed))

    def placed_closes(self, log):
        return lm.fast_closes(log, either_way=True)

    def lid(self, t):
        """How far the lids are closed at replay time t: 0 open, 1 closed.
        A lid closes faster than it opens: down in the first third of the
        blink, closed at its middle, up in the last half."""
        s, e = self.blink_start, self.blink_end
        if t < s or t >= e:
            return 0.0
        d = float(e - s)
        return min(1.0, (t - s) / (d / 3.0), (e - t) / (d / 2.0))

    def not_visible(self, t):
        return self.blink_start <= t < self.blink_end

    def extra_frames(self):
        d = self.blink_end - self.blink_start
        return {self.blink_start, self.blink_start + d // 3, self.blink_start + d // 2,
                self.blink_end, self.blink_close}

    def retina_labels(self):
        labels = Shake.retina_labels(self)
        for n in self.blink_cut:
            labels[n] = "cut by the blink"
        for n in self.after_spots:
            labels[n] = "%.1f µm off target" % self.aim["pulses"][n]["miss"]
        return labels

    def label_color(self, n):
        return SPOT_CUT if n in self.blink_cut else Shake.label_color(self, n)

    def label_at(self, n):
        """The cut spot and the first 3 after the blink are neighbours in a
        row and their labels are wider than the rings are apart: the 1st
        after the blink hangs one text line lower, the 2nd goes above its
        ring (LABEL_LINE_PX, at the scale of the "both" layout); the cut
        spot's and the 3rd's stay under their rings, three rings apart."""
        x, y = Shake.label_at(self, n)
        if n in self.after_spots:
            line = LABEL_LINE_PX * retina_layout(self, "both")["um_per_px"]
            k = self.after_spots.index(n)
            if k == 0:
                return x, y - line
            if k == 1:
                return x, spot_um(self, n)[1] + ring_radius(self) + 5 + line
        return x, y

    def captions(self):
        e = self.log["aim_error"]
        b = self.blink_info
        out = [c for c in Shake.captions(self) if c[0] != self.done]
        # At the gate close the cut comes first, so the close is the
        # caption's headline and the cut the line under it.
        out += [(self.blink_start, "blink: the eyelid hides the eye for %s ms" % b["length_ms"])]
        out += [(self.blink_close, "spot %02d cut by the blink, not fired again" % n)
                for n in self.blink_cut]
        out += [(self.blink_close, "the tracker reports the eye not visible: shutter closed %s ms "
                 "after the blink began" % b["delay_ms"])]
        out += [
            (self.blink_end, "eye visible again: aiming at its new position"),
            (self.after_end, "first shots after the blink: off by max %s µm (limit %d)"
             % (self.log["after_blink_um"], e["limit_um"])),
            (self.done, "%s · moving shots %d, off by max %s µm"
             % (self.done_caption(), e["moving_shots"], e["moving_um"])),
        ]
        return sorted(out, key=lambda c: c[0])


# Every (replay, video) pair logged, for lm.check_one_speed().
FRAMES = []


def at(take, t):
    t = int(t)
    if not take.start <= t <= take.end:
        raise lm.LaserReplayError("%d ns is outside the take" % t)
    v = video_ns(t)
    FRAMES.append((t, v))
    rr.set_time(TIMELINE, duration=np.timedelta64(t, "ns"))
    rr.set_time(VIDEO_TIMELINE, duration=np.timedelta64(v, "ns"))


def check_drawn_move(take):
    """No pulse while the eye is drawn away, except the one the sink cut
    because of the move, and only until it was cut."""
    for n, a, b in take.pulses:
        for t in range(a, b, FRAME_NS):
            if take.shift_mm(t) > 0.0 and not (getattr(take, "cut_spot", None) == n and
                                               t < take.close):
                raise lm.LaserReplayError("pulse %02d at %d ns while the eye is drawn %.2f mm "
                                          "away" % (n, t, take.shift_mm(t)))


def eye_axes(toward):
    """u from the head into the eye; a to the right and b up, as seen from the head."""
    u = rp.unit(toward)
    b = np.array([0.0, 0.0, 1.0])
    a = rp.unit(np.cross(u, b))
    return u, a, b


def spot_points(take, eye, toward):
    """Spot n -> point on the eye's visible surface (mm), from the log's x, y."""
    u, a, b = eye_axes(toward)
    centre = np.array(eye) + u * rp.EYE_RADIUS_MM
    out = {}
    for n in range(1, lm.SPOTS + 1):
        x, y = take.log["fired"].get(n) or lm.grid_xy(n, take.log["started"])
        p = np.array(eye) + a * x / 1000.0 + b * y / 1000.0
        out[n] = (centre + rp.unit(p - centre) * (rp.EYE_RADIUS_MM + SPOT_LIFT_MM)).tolist()
    return out


def firing_at(take, t):
    for n, p0, p1 in take.pulses:
        if p0 <= t < p1:
            return n
    return None


def shift_side(toward):
    """The direction the eye is drawn moving: across the beam, horizontal.
    The close-up sees it almost whole (up on screen), the view from the
    laser head sees it as a move to the side."""
    return eye_axes(toward)[1]


def log_spots(take, spots, tip, side, beam=True):
    """Colours of the 25 spots, the beam, the cut crosses; at every change.
    The spots ride on the eye's transform; the beam's end follows the eye.
    beam=False: the caller draws the beam (scene shake)."""
    changes = {take.start} | {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    beam_moves = {t for t in take.move_frames() if firing_at(take, t)} if beam else set()
    cut = set(take.log["cut"])
    pos = [spots[n] for n in range(1, lm.SPOTS + 1)]
    _, a, b = eye_axes(np.subtract(spots[13], tip))
    for t in sorted(changes | beam_moves):
        at(take, t)
        if t in changes:
            colors, crosses = [], []
            for n, p0, p1 in take.pulses:
                if t < p0:
                    colors.append(SPOT_WAITING)
                elif t < p1:
                    colors.append(SPOT_FIRING)
                elif n in cut:
                    colors.append(SPOT_CUT)
                    c = np.array(spots[n])
                    r = SPOT_RADIUS_MM * 1.6
                    crosses += [[(c - r * a - r * b).tolist(), (c + r * a + r * b).tolist()],
                                [(c - r * a + r * b).tolist(), (c + r * a - r * b).tolist()]]
                else:
                    colors.append(SPOT_FULL)
            rr.log(ROOT + "/eye/spots", rr.Points3D(pos, radii=[SPOT_RADIUS_MM] * len(pos),
                                                    colors=colors))
            rr.log(ROOT + "/eye/cut", rr.LineStrips3D(crosses, radii=[0.03],
                                                      colors=[[30, 30, 30]] * len(crosses)))
        if not beam:
            continue
        firing = firing_at(take, t)
        end = (np.array(spots[firing]) + side * take.shift_mm(t)).tolist() if firing else None
        rr.log(ROOT + "/beam", rr.LineStrips3D([[tip, end]] if firing else [],
                                               radii=[BEAM_RADIUS_MM], colors=[BEAM_COLOR]))


def circle(centre, right, up, r, n=96):
    return [(centre + r * (math.cos(2 * math.pi * k / n) * right +
                           math.sin(2 * math.pi * k / n) * up)).tolist() for k in range(n + 1)]


def log_eye_move(take, toward, eye, close, side):
    """The eye's shift, the red flash and contour around it, the arrow.
    The contour is the eyeball's outline as the close-up camera sees it:
    a circle across the line of sight through the centre of the ball."""
    a = side
    centre = np.array(eye) + rp.unit(toward) * rp.EYE_RADIUS_MM
    sight = centre - np.array(close["position"])
    dist = float(np.linalg.norm(sight))
    v = sight / dist
    e1 = rp.unit(np.cross(v, close["up"]))
    e2 = np.cross(e1, v)
    outline = rp.EYE_RADIUS_MM * dist / math.sqrt(dist ** 2 - rp.EYE_RADIUS_MM ** 2)
    ring = circle(centre, e1, e2, outline + CONTOUR_GAP_MM)
    # The arrow stands beside the eye and points the way it moved.
    top = centre + close["right"] * (outline + 7.0) - a * EYE_SHIFT_MM * 1.5
    for t in take.move_frames():
        at(take, t)
        away = take.moved <= t < take.steady
        rr.log(ROOT + "/eye", rr.Transform3D(translation=(a * take.shift_mm(t)).tolist()))
        if away and t < take.moved + FLASH_NS:
            # The flash: wide and bright at the move, narrowing to the contour.
            k = 1.0 - (t - take.moved) / FLASH_NS
            width = CONTOUR_WIDTH_MM + (FLASH_WIDTH_MM - CONTOUR_WIDTH_MM) * k
            color = [255, int(45 + 70 * k), int(35 + 50 * k)]
        else:
            width, color = CONTOUR_WIDTH_MM, ALERT_COLOR
        rr.log(ROOT + "/eye/alert", rr.LineStrips3D([ring] if away else [], radii=[width],
                                                    colors=[color]))
        rr.log(ROOT + "/moved", rr.Arrows3D(
            origins=[top.tolist()] if away else [],
            vectors=[(a * EYE_SHIFT_MM * 3.0).tolist()] if away else [],
            radii=[0.7], colors=[ALERT_COLOR], labels=["eye moved"] if away else [],
            show_labels=True))


def eye_turn_deg(x_um, y_um):
    """The angle the close-up turns the eye by for an offset on the retina:
    the model's angle (EYE_UM_PER_DEG), EYE_DRAW_GAIN times larger."""
    return math.hypot(x_um, y_um) / EYE_UM_PER_DEG * EYE_DRAW_GAIN


def eye_rotation(toward, x_um, y_um):
    """3x3 rotation about the eyeball's centre that moves the front of the
    eye toward (x, y) on the retina as seen from the laser head (a right,
    b up), by eye_turn_deg."""
    u, a, b = eye_axes(toward)
    d = math.hypot(x_um, y_um)
    if d == 0.0:
        return np.eye(3)
    way = (a * x_um + b * y_um) / d
    k = rp.unit(np.cross(way, u))
    th = math.radians(eye_turn_deg(x_um, y_um))
    kx = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.eye(3) + math.sin(th) * kx + (1.0 - math.cos(th)) * (kx @ kx)


def shake_frames(take):
    """Real times at which the close-up's eye is logged: every FRAME_NS of
    the take, every pulse edge and every fast close's edges."""
    out = set(range(take.start, take.end + 1, FRAME_NS))
    out |= {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    out |= {c["close"] for c in take.closes} | {c["open"] for c in take.closes}
    out |= take.extra_frames()
    return sorted(t for t in out if take.start <= t <= take.end)


def spots_camera(eye, toward):
    """The view from the laser head (scenes A, B, C): its position and the
    unit vector from the eye's front point back to it."""
    u, _, b = eye_axes(toward)
    tilt = math.radians(SPOTS_VIEW_TILT_DEG)
    back = -math.cos(tilt) * u + math.sin(tilt) * b
    return np.array(eye) + back * SPOTS_VIEW_DISTANCE_MM, back


def log_shake_eye(take, spots, tip, toward, eye):
    """Scene shake, the view from the laser head: the eye (ball and spots)
    turns about its centre by the model; the beam ends where the aim held
    then points on the eye (the same turn for the aim); a blue contour and
    a label while a shot fires during a microsaccade, a red one while the
    gate is closed for an expected miss over the limit. The contour is a
    ring across the view's line of sight through the eye's front point; it
    stays put while the eye turns."""
    centre = np.array(eye) + rp.unit(toward) * rp.EYE_RADIUS_MM
    _, back = spots_camera(eye, toward)
    _, _, b = eye_axes(toward)
    e1 = rp.unit(np.cross(b, back))
    e2 = np.cross(back, e1)
    front = np.array(eye) + back * 0.05
    contour = circle(front, e1, e2, SPOTS_CONTOUR_MM)
    label_at = (front + e2 * (SPOTS_CONTOUR_MM - 0.35)).tolist()
    blink = take.scene == "shake-blink"
    for t in shake_frames(take):
        at(take, t)
        if blink:
            log_lids(eye, toward, take.not_visible(t), take.lid(t))
        ex, ey = take.eye(t)
        rot = eye_rotation(toward, ex, ey)
        rr.log(ROOT + "/eye", rr.Transform3D(translation=(centre - rot @ centre).tolist(),
                                             mat3x3=rot))
        n = firing_at(take, t)
        aim = take.aim_at(n, t) if n else None
        if aim is not None:
            ra = eye_rotation(toward, aim[0], aim[1])
            end = (ra @ (np.array(spots[n]) - centre) + centre).tolist()
            rr.log(ROOT + "/beam", rr.LineStrips3D([[tip, end]], radii=[BEAM_RADIUS_MM],
                                                   colors=[BEAM_COLOR]))
        else:
            rr.log(ROOT + "/beam", rr.LineStrips3D([], radii=[BEAM_RADIUS_MM],
                                                   colors=[BEAM_COLOR]))
        fast = take.closed_fast(t)
        moving = n in take.moving
        if fast:
            color, text = ALERT_COLOR, "eye too fast: shutter closed"
        elif moving:
            color, text = MOVING_COLOR, "firing while the eye moves"
        else:
            color, text = None, None
        rr.log(ROOT + "/contour", rr.LineStrips3D([contour] if color else [],
                                                  radii=[SPOTS_CONTOUR_WIDTH_MM],
                                                  colors=[color or MOVING_COLOR]))
        rr.log(ROOT + "/contour_label", rr.Points3D(
            [label_at] if text else [], radii=[0.05], colors=[color or MOVING_COLOR],
            labels=[text] if text else [], show_labels=True))


def lid_edges(closed):
    """(upper edge, lower edge) theta in degrees for lids closed 0..1."""
    return (LID_UPPER_OPEN_DEG + closed * (LID_MEET_DEG - LID_UPPER_OPEN_DEG),
            LID_LOWER_OPEN_DEG + closed * (LID_MEET_DEG - LID_LOWER_OPEN_DEG))


def lid_point(centre, toward, theta_deg, phi_deg, radius):
    """The point of the sphere about centre at (theta, phi), and its
    direction from the centre: theta about the eye's horizontal axis from
    the front up, phi toward the side (lid caps, LID_* above)."""
    u, a, b = eye_axes(toward)
    th, ph = math.radians(theta_deg), math.radians(phi_deg)
    d = math.cos(ph) * (math.cos(th) * -u + math.sin(th) * b) + math.sin(ph) * a
    return centre + radius * d, d


def lid_angles(centre, toward, p):
    """(theta, phi) in degrees of point p about the eye's centre."""
    u, a, b = eye_axes(toward)
    d = rp.unit(np.asarray(p) - centre)
    return (math.degrees(math.atan2(d.dot(b), d.dot(-u))),
            math.degrees(math.asin(max(-1.0, min(1.0, d.dot(a))))))


def lid_cap(centre, toward, th0, th1, n_th=24, n_ph=48):
    """A cap of the lid sphere from theta th0 to th1, shaded (normals out)."""
    r = rp.EYE_RADIUS_MM + LID_GAP_MM
    pos, nrm = [], []
    for i in range(n_th + 1):
        th = th0 + (th1 - th0) * i / n_th
        for j in range(n_ph + 1):
            ph = -LID_SIDE_DEG + 2.0 * LID_SIDE_DEG * j / n_ph
            p, d = lid_point(centre, toward, th, ph, r)
            pos.append(p.tolist())
            nrm.append(d.tolist())
    tri = []
    w = n_ph + 1
    for i in range(n_th):
        for j in range(n_ph):
            p0 = i * w + j
            tri += [[p0, p0 + w, p0 + w + 1], [p0, p0 + w + 1, p0 + 1]]
    return rr.Mesh3D(vertex_positions=pos, vertex_normals=nrm,
                     vertex_colors=[LID_COLOR] * len(pos), triangle_indices=tri)


def log_lids(eye, toward, on, closed):
    """The upper and lower lids and the lashes on the upper edge; nothing
    outside the blink (on False)."""
    centre = np.array(eye) + rp.unit(toward) * rp.EYE_RADIUS_MM
    if not on:
        empty = rr.Mesh3D(vertex_positions=np.zeros((0, 3)), triangle_indices=np.zeros((0, 3)))
        rr.log(ROOT + "/lid/upper", empty)
        rr.log(ROOT + "/lid/lower", empty)
        rr.log(ROOT + "/lid/lashes", rr.LineStrips3D([], radii=[LASH_RADIUS_MM],
                                                      colors=[LASH_COLOR]))
        return
    up, low = lid_edges(closed)
    rr.log(ROOT + "/lid/upper", lid_cap(centre, toward, up, LID_FAR_DEG))
    rr.log(ROOT + "/lid/lower", lid_cap(centre, toward, -LID_FAR_DEG, low))
    r = rp.EYE_RADIUS_MM + LID_GAP_MM + LASH_RADIUS_MM
    lashes = [lid_point(centre, toward, up, -LID_SIDE_DEG + 2.0 * LID_SIDE_DEG * j / 64, r)[0]
              .tolist() for j in range(65)]
    rr.log(ROOT + "/lid/lashes", rr.LineStrips3D([lashes], radii=[LASH_RADIUS_MM],
                                                 colors=[LASH_COLOR]))


def log_shutter(take, pts, close):
    p = (np.array(pts[3]) - close["up"] * SHUTTER_BELOW_MM).tolist()
    marks = [(take.start, False)]
    for a, b in take.allowed:
        marks += [(a, True), (b, False)]
    for t, on in marks:
        if not take.start <= t <= take.end:
            continue
        at(take, t)
        rr.log(ROOT + "/shutter", rr.Points3D(
            [p], radii=[SHUTTER_RADIUS_MM], colors=[ALLOWED_COLOR if on else CLOSED_COLOR],
            labels=["laser allowed" if on else "shutter closed"], show_labels=True))


CHAIN = ("source", "relay A", "relay B", "sink")


def log_chain(take):
    """The signal path as four boxes; relay B red while dead; the sink's state."""
    xs = [0.0, 3.2, 6.4, 9.6]
    marks = {take.start} | {t for _, t in take.states}
    if take.killed is not None:
        marks |= {take.killed, take.restart}
    for t in sorted(marks):
        at(take, t)
        dead = take.killed is not None and take.killed <= t < take.restart
        state = take.state_before
        for s, ts in take.states:
            if ts <= t:
                state = s
        colors = [NODE_COLOR, NODE_COLOR, DEAD_COLOR if dead else NODE_COLOR,
                  STATE_COLOR.get(state, NODE_COLOR)]
        labels = ["source", "relay A", "relay B · killed" if dead else "relay B",
                  "sink · %s" % state]
        rr.log("chain/nodes", rr.Boxes2D(centers=[[x, 0.0] for x in xs],
                                         half_sizes=[[1.2, 0.55]] * 4, colors=colors,
                                         labels=labels, show_labels=True, radii=[0.04]))
        link = [NODE_COLOR, DEAD_COLOR if dead else NODE_COLOR, DEAD_COLOR if dead else NODE_COLOR]
        rr.log("chain/links", rr.Arrows2D(origins=[[x + 1.25, 0.0] for x in xs[:3]],
                                          vectors=[[0.7, 0.0]] * 3, colors=link, radii=[0.06]))


def caption_doc(take, upto):
    caps = [c for t, c in take.captions() if t <= upto]
    stand = [text for a, b, text in take.standing() if a <= upto < b]
    # The caption before this one.
    old = "  \n".join("· " + c for c in reversed(caps[:-1][-1:]))
    head = ("**Replay of a recorded run on the emulated QNX guest**: %s. Slowed down %d×. %s"
            % (take.title, SLOWDOWN, take.note)) if take.head else ""
    stand_md = "".join("## %s\n\n" % s for s in stand)
    return "# %s\n\n%s%s\n\n%s" % (caps[-1], stand_md, old, head)


def clock_text(t):
    return "# Slowed down %d× · %+.1f ms from laser start (real time)" % (SLOWDOWN, t / 1e6)


def log_text(take):
    caps = take.captions()
    times = set(range(take.start, take.end + 1, FRAME_NS)) | {t for t, _ in caps}
    times |= {take.done, take.end} | {t for _, t in take.states} | \
        {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    for t in sorted(x for x in times if take.start <= x <= take.end):
        at(take, t)
        rr.log("clock", rr.TextDocument(clock_text(t), media_type=rr.MediaType.MARKDOWN))
    marks = {t for t, _ in caps}
    for a, b, _ in take.standing():
        marks |= {a, b}
    for t in sorted(marks):
        at(take, t)
        rr.log("caption", rr.TextDocument(caption_doc(take, t),
                                          media_type=rr.MediaType.MARKDOWN))
    for t, text, level in take.events():
        at(take, t)
        rr.log("events", rr.TextLog(text, level=level))


def scr(x, y):
    """Retina um to the 2D view: y up on screen (a Rerun 2D view points y down)."""
    return [float(x), -float(y)]


def spot_um(take, n):
    return take.log["fired"].get(n) or lm.grid_xy(n, take.log["started"])


def ring(x, y, r, n=48):
    return [scr(x + r * math.cos(2 * math.pi * k / n), y + r * math.sin(2 * math.pi * k / n))
            for k in range(n + 1)]


def retina_frames(take):
    """Real times at which the retina panel is logged: every FRAME_NS of the
    take, every pulse edge, the saccade's edges and the fast closes' edges."""
    out = set(range(take.start, take.end + 1, FRAME_NS))
    out |= {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    out |= {t for t in (take.eye_start, take.jump_start, take.jump_end)
            if take.start <= t <= take.end}
    out |= {c["close"] for c in take.closes} | {c["open"] for c in take.closes}
    if take.killed is not None:
        out |= {take.killed, take.restart}
    out |= take.extra_frames()
    return sorted(t for t in out | {take.end} if take.start <= t <= take.end)


def retina_bounds(take):
    """(x0, x1, y0, y1) um: every ring over the take and every cross, plus
    RETINA_MARGIN_UM. Fixed for the whole take."""
    if getattr(take, "_retina_bounds", None) is None:
        take._retina_bounds = _retina_bounds(take)
    return take._retina_bounds


def _retina_bounds(take):
    r = ring_radius(take)
    xs, ys = [], []
    for t in retina_frames(take):
        ex, ey = take.eye(t)
        for n in range(1, lm.SPOTS + 1):
            x, y = spot_um(take, n)
            xs += [x + ex - r, x + ex + r]
            ys += [y + ey - r, y + ey + r]
    for n, a, _ in take.pulses:
        ax, ay = take.eye(a)
        x, y = spot_um(take, n)
        for t in (a, take.end):
            ex, ey = take.eye(t)
            xs += [x - ax + ex - CROSS_HALF_UM, x - ax + ex + CROSS_HALF_UM]
            ys += [y - ay + ey - CROSS_HALF_UM, y - ay + ey + CROSS_HALF_UM]
    m = RETINA_MARGIN_UM
    return (min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m)


def retina_layout(take, layout="full"):
    """The retina view in um: the data frame (retina_bounds), the visible
    area of the layout's view shape around it and the um per pixel of
    its view (RETINA_PANEL_PX).
    The axis labels take AXIS_LEFT_PX and AXIS_BOTTOM_PX, the legend at
    least LEGEND_PX on the right; the frame fills the height or the width
    left, whichever is reached first. Width to spare goes to the right,
    to the legend; height to spare is split evenly above and below, so
    nothing is kept free above the data."""
    x0, x1, y0, y1 = retina_bounds(take)
    pw, ph = RETINA_PANEL_PX[layout]
    a, s, b = AXIS_LEFT_PX / pw, LEGEND_PX / pw, AXIS_BOTTOM_PX / ph
    w = max((x1 - x0) / (1.0 - a - s), pw / ph * (y1 - y0) / (1.0 - b))
    h = w * ph / pw
    left = x0 - a * w
    spare = (h - (y1 - y0) - b * h) / 2.0
    return {"frame": (x0, x1, y0, y1),
            "view": (left, left + w, y0 - b * h - spare, y1 + spare),
            "um_per_px": w / pw}


def ring_radius(take):
    """A ring is the 50 um the aim must stay within (the laser script's limit)."""
    return float(take.log["aim_error"]["limit_um"])


def spot_color(take, n, t):
    """Grey before its pulse, red while it fires, then orange (yellow when
    cut); a moving shot's ring blue from the start of its pulse."""
    _, a, b = take.pulses[n - 1]
    if t < a:
        return SPOT_WAITING
    if n in take.moving:
        return MOVING_COLOR
    if t < b:
        return SPOT_FIRING
    return SPOT_CUT if n in take.log["cut"] else SPOT_FULL


def trail(take, n):
    """Where the beam went on the retina during pulse n, every 0.1 ms of
    its pulse: (replay ns, (x, y) um in the retina's frame) with x, y =
    spot + aim held then - eye then (the eye's transform adds the eye)."""
    _, a, b = take.pulses[n - 1]
    sx, sy = spot_um(take, n)
    out = []
    for t in range(a, b + 1, lm.AIM_STEP_NS):
        aim = take.aim_at(n, t)
        if aim is None:
            continue
        ex, ey = take.eye(t)
        out.append((t, (sx + aim[0] - ex, sy + aim[1] - ey)))
    return out


LEGEND = ("target (circle = allowed miss %d µm)", "laser burn: where the beam hit",
          "× without tracking: where it would hit",
          "blue: fired during a fast twitch, still on target")


# Scene shake-kill: the legend line while relay B is dead, two rows below
# the speed line (that line has two lines while the gate is closed).
BLIND_TEXT = "sink is blind: relay B dead"
BLIND_ROW = 2


def legend_row(take, k, layout):
    """(symbol x, row y) um of legend line k, right of the frame."""
    lay = retina_layout(take, layout)
    _, x1, _, y1 = lay["frame"]
    px = lay["um_per_px"]
    return x1 + LEGEND_GAP_PX * px, y1 - (LEGEND_TOP_PX + k * LEGEND_STEP_PX) * px


def legend_at(take, k, layout):
    """The text point of legend line k: its label centred in the room
    LEGEND_TEXT_PX right of the symbols."""
    px = retina_layout(take, layout)["um_per_px"]
    x, y = legend_row(take, k, layout)
    return scr(x + (LEGEND_SYMBOL_PX + LEGEND_TEXT_PX / 2.0) * px, y + LEGEND_TEXT_UP_PX * px)


def log_retina_static(take):
    """The frame, and for each layout the axes in um and the legend."""
    x0, x1, y0, y1 = retina_bounds(take)
    rr.log(RETINA + "/axes/frame", rr.LineStrips2D(
        [[scr(x0, y0), scr(x1, y0), scr(x1, y1), scr(x0, y1), scr(x0, y0)]],
        radii=[3.0], colors=[AXIS_COLOR]), static=True)
    for layout in RETINA_PANEL_PX:
        log_retina_labels(take, layout)


def log_retina_labels(take, layout):
    lay = retina_layout(take, layout)
    x0, x1, y0, y1 = lay["frame"]
    px = lay["um_per_px"]
    base = "%s/%s" % (RETINA, layout)
    ticks, pos, labels = [], [], []
    for v in range(int(math.ceil(x0 / TICK_UM)) * TICK_UM, int(x1) + 1, TICK_UM):
        ticks.append([scr(v, y0), scr(v, y0 + TICK_PX * px)])
        pos.append(scr(v, y0 - TICK_LABEL_DOWN_PX * px))
        labels.append("%d" % v)
    for v in range(int(math.ceil(y0 / TICK_UM)) * TICK_UM, int(y1) + 1, TICK_UM):
        if v - y0 < TICK_LABEL_PX * px or y1 - v < TICK_LABEL_PX * px:
            continue  # its label would sit on the x axis's first label or the axis title
        ticks.append([scr(x0, v), scr(x0 + TICK_PX * px, v)])
        pos.append(scr(x0 - TICK_LABEL_PX * px, v + LEGEND_TEXT_UP_PX * px))
        labels.append("%d" % v)
    # The y title hangs from the top of the frame, left of the axis: no
    # room is kept above the data for it.
    pos += [scr((x0 + x1) / 2, y0 - AXIS_TITLE_DOWN_PX * px),
            scr(x0 - TICK_LABEL_PX * px, y1 - Y_TITLE_DOWN_PX * px)]
    labels += ["x, µm (laser head's scanner)", "y, µm"]
    rr.log(base + "/axes/ticks", rr.LineStrips2D(ticks, radii=[3.0],
                                                 colors=[AXIS_COLOR] * len(ticks)), static=True)
    rr.log(base + "/axes/labels", rr.Points2D(pos, radii=[0.1] * len(pos),
                                                colors=[[170, 174, 184]] * len(pos),
                                                labels=labels, show_labels=True), static=True)
    # The legend, right of the frame (outside it, so nothing of the take
    # runs under it).
    lx, ly = legend_row(take, 0, layout)
    step = LEGEND_STEP_PX * px
    r = ring_radius(take)
    rr.log(base + "/legend/ring", rr.LineStrips2D(
        [ring(lx, ly, r), ring(lx, ly - 3 * step, r)], radii=[RING_LINE_UM],
        colors=[SPOT_FULL, MOVING_COLOR]), static=True)
    rr.log(base + "/legend/trail", rr.LineStrips2D(
        [[scr(lx - 30, ly - step - 8), scr(lx + 30, ly - step + 8)]],
        radii=rr.Radius.ui_points(TRAIL_PT), colors=[SPOT_FULL]), static=True)
    c = (lx, ly - 2 * step)
    h = CROSS_HALF_UM
    rr.log(base + "/legend/cross", rr.LineStrips2D(
        [[scr(c[0] - h, c[1] - h), scr(c[0] + h, c[1] + h)],
         [scr(c[0] - h, c[1] + h), scr(c[0] + h, c[1] - h)]],
        radii=[4.0], colors=[CROSS_COLOR] * 2), static=True)
    texts = [LEGEND[0] % int(r)] + list(LEGEND[1:])
    rr.log(base + "/legend/text", rr.Points2D(
        [legend_at(take, k, layout) for k in range(len(texts))], radii=[0.1] * len(texts),
        colors=[[200, 202, 210]] * len(texts), labels=texts, show_labels=True), static=True)


def speed_label(take, t):
    """The legend's speed line at replay time t and whether it is red (the
    gate closed for an expected miss over the limit)."""
    v = take.speed(t)
    c = take.closed_fast(t)
    if c:
        return "eye speed now %.0f µm/s\nexpected miss over %d µm" % (v, c["limit_um"]), True
    return "eye speed now %.0f µm/s" % v, False


def log_retina(take):
    """The retina as the laser head sees it: the rings ride on the model
    eye (a transform); each pulse's trail grows during the pulse where the
    beam went on the retina, then rides with the retina; a moving shot's
    ring is blue with its miss beside it; the grey crosses where an aim
    without tracking would have hit."""
    r = ring_radius(take)
    rings = [ring(*spot_um(take, n), r) for n in range(1, lm.SPOTS + 1)]
    changes = {take.start} | {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    cross = {}
    for n, a, _ in take.pulses:
        ex, ey = take.eye(a)
        x, y = spot_um(take, n)
        cross[n] = (x - ex, y - ey)
    trails = {n: trail(take, n) for n, _, _ in take.pulses}
    h = CROSS_HALF_UM
    speed_at = {layout: legend_at(take, len(LEGEND), layout) for layout in RETINA_PANEL_PX}
    # Scenes shake-kill and shake-blink: one more line, below the speed line's two.
    blind_at = {layout: legend_at(take, len(LEGEND) + BLIND_ROW, layout)
                for layout in RETINA_PANEL_PX}
    for t in retina_frames(take):
        at(take, t)
        ex, ey = take.eye(t)
        rr.log(RETINA + "/eye", rr.Transform3D(translation=[ex, -ey, 0.0]))
        text, red = speed_label(take, t)
        for layout, p in speed_at.items():
            rr.log("%s/%s/speed" % (RETINA, layout), rr.Points2D(
                [p], radii=[0.1], colors=[ALERT_COLOR if red else SPEED_COLOR],
                labels=[text], show_labels=True))
        if take.scene == "shake-kill":
            blind = take.blind(t)
            for layout, p in blind_at.items():
                rr.log("%s/%s/blind" % (RETINA, layout), rr.Points2D(
                    [p] if blind else [], radii=[0.1], colors=[ALERT_COLOR],
                    labels=[BLIND_TEXT] if blind else [], show_labels=True))
        if take.scene == "shake-blink":
            hidden = take.not_visible(t)
            for layout, p in blind_at.items():
                rr.log("%s/%s/blink" % (RETINA, layout), rr.Points2D(
                    [p] if hidden else [], radii=[0.1], colors=[ALERT_COLOR],
                    labels=[BLINK_TEXT] if hidden else [], show_labels=True))
        for n, a, b in take.pulses:
            if a <= t <= b:
                pts = [scr(*p) for s, p in trails[n] if s <= t]
                color = spot_color(take, n, t) if n in take.moving else (
                    SPOT_FIRING if t < b else spot_color(take, n, t))
                rr.log(RETINA + "/eye/trails/%02d" % n, rr.LineStrips2D(
                    [pts] if len(pts) > 1 else [], radii=rr.Radius.ui_points(TRAIL_PT),
                    colors=[color],
                    draw_order=30.0))
        if t not in changes:
            continue
        rr.log(RETINA + "/eye/rings", rr.LineStrips2D(
            rings, radii=[RING_LINE_UM],
            colors=[spot_color(take, n, t) for n in range(1, lm.SPOTS + 1)],
            draw_order=10.0))
        on = [n for n, a, _ in take.pulses if a <= t]
        labels = take.retina_labels()
        shown = [n for n in sorted(labels) if n in on]
        rr.log(RETINA + "/eye/moving", rr.Points2D(
            [scr(*take.label_at(n)) for n in shown],
            radii=[0.1] * len(shown),
            colors=[take.label_color(n) for n in shown],
            labels=[labels[n] for n in shown],
            show_labels=True, draw_order=40.0))
        strips = []
        for n in on:
            x, y = cross[n]
            strips += [[scr(x - h, y - h), scr(x + h, y + h)],
                       [scr(x - h, y + h), scr(x + h, y - h)]]
        rr.log(RETINA + "/eye/untracked", rr.LineStrips2D(
            strips, radii=[4.0], colors=[CROSS_COLOR] * len(strips), draw_order=20.0))


def log_fixed_camera(close, aspect=rp.CLOSEUP_ASPECT):
    """The close-up camera, one place for the whole take (no camera move)."""
    path = ROOT + "/camera"
    rr.log(path, rr.Pinhole(
        fov_y=math.radians(rp.FOV_Y_DEG), aspect_ratio=aspect,
        camera_xyz=rr.ViewCoordinates.RUB, image_plane_distance=0.001,
        line_width=0.0), static=True)
    rot = np.column_stack([close["right"], close["up"], close["back"]])
    rr.log(path, rr.Transform3D(translation=close["position"].tolist(), mat3x3=rot),
           static=True)


# Scene "shake": the panels that open alone (scripts/replay_view.py --panel).
ONE_PANEL = ("retina", "spots")


def panel_rbl(rrd, panel):
    """The layout file of one panel next to the recording: laser-shake-retina.rbl."""
    return "%s-%s.rbl" % (os.path.splitext(rrd)[0], panel)


def blueprint(take, eye, toward, panel="both"):
    """The layout. Scene "shake" also has one-panel layouts (panel
    "retina", or "spots": the spots view with the signal path under it)
    alone between the caption and the clock, for a full-screen take."""
    if panel != "both" and take.scene not in SHAKE_SCENES:
        raise lm.LaserReplayError("only scenes shake, shake-kill and shake-blink have one-panel "
                                  "layouts, not %s" % take.scene)
    _, _, b = eye_axes(toward)
    spots_cam = rrb.EyeControls3D(
        kind=rrb.Eye3DKind.Orbital, position=spots_camera(eye, toward)[0].tolist(),
        look_target=eye, eye_up=b.tolist())
    main = rrb.Spatial3DView(
        name="laser head and eye", origin="/" + ROOT,
        eye_controls=rrb.EyeControls3D(tracking_entity="/%s/camera" % ROOT),
        background=[14, 15, 19], line_grid=False)
    if take.scene in SHAKE_SCENES:
        # Scenes C and D draw their contours (log_shake_eye) for this view.
        name = "%s (%s)" % (SPOTS_NAME, SPOTS_NOTE)
        contents = ["$origin/eye/**", "$origin/beam", "$origin/contour",
                    "$origin/contour_label"]
        if take.scene == "shake-blink":
            contents.append("$origin/lid/**")
    else:
        name = SPOTS_NAME
        contents = ["$origin/eye/**", "- $origin/eye/alert", "$origin/beam"]
    spots = rrb.Spatial3DView(
        name=name, origin="/" + ROOT, contents=contents,
        eye_controls=spots_cam, background=[14, 15, 19], line_grid=False)
    chain = rrb.Spatial2DView(
        name="signal path", origin="/chain",
        visual_bounds=rrb.VisualBounds2D(x_range=[-1.6, 11.2], y_range=[-0.9, 1.9]),
        background=[14, 15, 19])
    if take.scene in SHAKE_SCENES:
        layout = "full" if panel == "retina" else "both"
        vx0, vx1, vy0, vy1 = retina_layout(take, layout)["view"]
        retina = rrb.Spatial2DView(
            name="retina, µm (laser head's view)", origin="/" + RETINA,
            contents=["$origin/**"] + ["- $origin/%s/**" % other
                                       for other in RETINA_PANEL_PX if other != layout],
            visual_bounds=rrb.VisualBounds2D(x_range=[vx0, vx1], y_range=[-vy1, -vy0]),
            background=[14, 15, 19])
        right = rrb.Vertical(spots, chain, row_shares=[3, 2])
        middle = {"retina": retina, "spots": right}.get(panel) or rrb.Horizontal(
            retina, right, column_shares=[60, 40])
        closeup = rrb.Vertical(
            rrb.TextDocumentView(name="caption", origin="/caption", titlebar=False),
            middle,
            rrb.TextDocumentView(name="clock", origin="/clock", titlebar=False),
            row_shares=CAPTION_ROWS_C, name="close-up")
    else:
        closeup = rrb.Vertical(
            rrb.TextDocumentView(name="caption", origin="/caption", titlebar=False),
            rrb.Horizontal(
                main,
                rrb.Vertical(spots, chain, row_shares=[3, 2]),
                column_shares=[3, 2]),
            rrb.TextDocumentView(name="clock", origin="/clock", titlebar=False),
            row_shares=[4, 9, 1.4], name="close-up")
    # The event log lists the whole take at once, later events too, so it
    # has its own tab and stays out of the close-up.
    events = rrb.TextLogView(name="events", origin="/events")
    return rrb.Blueprint(
        rrb.Tabs(closeup, events, active_tab=0),
        rrb.TimePanel(state="collapsed", timeline=VIDEO_TIMELINE, playback_speed=1.0,
                      play_state="paused", loop_mode="selection",
                      time_selection=rrb.components.AbsoluteTimeRange(
                          min=video_ns(take.start), max=video_ns(take.end))),
        rrb.BlueprintPanel(state="collapsed"),
        rrb.SelectionPanel(state="collapsed"),
        collapse_panels=False,
    )


def make_take(scene, log, pose, faults_path):
    if scene == "eye-moved":
        return EyeMoved(log, pose)
    if scene == "shake":
        return Shake(log, pose)
    if scene == "shake-blink":
        return ShakeBlink(log, pose)
    if not faults_path:
        raise lm.LaserReplayError("scene %s needs --faults" % scene)
    if scene == "shake-kill":
        return ShakeKill(log, pose, lm.parse_faults(faults_path))
    return KillMove(log, pose, lm.parse_faults(faults_path))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scene", required=True,
                    choices=("eye-moved", "kill-move", "shake", "shake-kill", "shake-blink"))
    ap.add_argument("--log", required=True)
    ap.add_argument("--faults", help="the run's fault marks (kill-move, shake-kill: "
                    "late-faults.txt)")
    ap.add_argument("--pose", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    log = lm.parse_log(a.log)
    pose = treat_pose(a.pose)
    take = make_take(a.scene, log, pose, a.faults)
    check_drawn_move(take)

    pts = rp.arm_points(pose["joints"])
    eye = rp.mm(pose["eye_point"])
    tip = pts[3]
    toward = [eye[0] - tip[0], eye[1] - tip[1], 0.0]
    tool_dir = np.subtract(pts[2], pts[3]).tolist()

    del FRAMES[:]
    rr.init(APP_ID, spawn=False)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    bp = blueprint(take, eye, toward)
    if take.scene in SHAKE_SCENES:
        # The viewer keeps a layout stored inside the .rrd over a .rbl
        # opened with it, so scene C's .rrd carries none: its layouts are
        # the .rbl files, and scripts/replay_view.py --panel opens one.
        rr.save(a.out)
        for panel in ONE_PANEL:
            blueprint(take, eye, toward, panel).save(APP_ID, panel_rbl(a.out, panel))
    else:
        rr.save(a.out, default_blueprint=bp)
    bp.save(APP_ID, os.path.splitext(a.out)[0] + ".rbl")

    rr.log(ROOT, rr.ViewCoordinates.RIGHT_HAND_Y_UP, static=True)
    rp.log_base(ROOT)
    rr.log(ROOT + "/arm/tool", rp.tool_mesh(float(np.linalg.norm(
        np.subtract(pts[3], pts[2])))), static=True)
    rp.log_arm(ROOT, pts, rp.NET_COLOR["ours"], static=True)
    rr.log(ROOT + "/eye/ball", rp.eye_mesh(eye, toward), static=True)

    mid = (np.array(eye) + np.array(tip)) / 2.0
    close = rp.closeup_frame(eye, toward, tool_dir, width_mm=CLOSEUP_WIDTH_MM, look_at=mid)
    log_fixed_camera(close)

    side = shift_side(toward)
    spots = spot_points(take, eye, toward)
    if take.scene in SHAKE_SCENES:
        log_spots(take, spots, tip, side, beam=False)
        log_shake_eye(take, spots, tip, toward, eye)
    else:
        log_spots(take, spots, tip, side)
        log_eye_move(take, toward, eye, close, side)
    log_shutter(take, pts, close)
    log_chain(take)
    if take.scene in SHAKE_SCENES:
        log_retina_static(take)
        log_retina(take)
    log_text(take)
    rr.disconnect()
    frames = lm.check_one_speed(FRAMES, SLOWDOWN)

    print("laser replay, scene %s: treatment pose %.3f mm from the eye (log %s mm); "
          "%d spots, %d full, %d cut, unaccounted %d"
          % (take.scene, pose["eye_um"] / 1000.0, log["treat_mm"], lm.SPOTS,
             log["done"]["full"], log["done"]["cut"], log["unaccounted"]))
    for t, c in take.captions():
        print("  %+10.3f ms  video %7.3f s  %s" % (t / 1e6, video_ns(t) / 1e9, c))
    for t0, t1, text in take.standing():
        print("  %+10.3f .. %+.3f ms  video %7.3f .. %.3f s  %s"
              % (t0 / 1e6, t1 / 1e6, video_ns(t0) / 1e9, video_ns(t1) / 1e9, text))
    print("one speed: %d frames, every one on screen at real time x %d"
          % (frames, SLOWDOWN))
    print("take %.3f s real, %.3f s on screen, from %.3f s to %.3f s of screen time "
          "(procedure %.3f s real, %.3f s on screen)"
          % ((take.end - take.start) / 1e9, (video_ns(take.end) - video_ns(take.start)) / 1e9,
             video_ns(take.start) / 1e9, video_ns(take.end) / 1e9,
             take.done / 1e9, video_ns(take.done) / 1e9))
    print("wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except lm.LaserReplayError as e:
        print("laser_replay_rrd: FAIL: %s" % e, file=sys.stderr)
        sys.exit(1)
