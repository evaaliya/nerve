"""Replay of one real laser procedure run as a Rerun recording; three scenes.

    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene eye-moved \\
        --log replay/kept-laser/calm-02.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-eye-moved.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene kill-move \\
        --log replay/kept-laser/kill-move-01.txt \\
        --faults replay/kept-laser/late-faults.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-kill-move.rrd
    build/replay/venv/bin/python scripts/laser_replay_rrd.py --scene drift \\
        --log replay/kept-laser/drift-01.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-drift.rrd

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

Scene "drift" (drift run 1 of 2026-12-09 22:38): the source's model eye
drifts 300 um/s and the sink aims each spot at where the eye will be;
the eye jumps 1000 um, the sink sees it move faster than 2000 um/s and
the shutter stays closed until the eye is steady; the pattern goes on,
aimed at the new place. Its main panel is the retina as the laser head's
scanner sees it, to scale in um: the 25 spot rings ride on the model
eye, each shot appears where the sink aimed it and the grey crosses
where an aim without tracking would have been.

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
Scene "drift", retina panel: the ring radius is the 50 um aim limit; a
shot is a burn on the retina, so it appears at its aim at the start of
its pulse and then rides with the retina, and so does a cross; the
velocity arrow's length is the eye's speed times ARROW_S; the dot sizes.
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
# Scene "drift", the retina panel (um, the scanner's coordinates).
RETINA = "retina"
RETINA_MARGIN_UM = 200.0
SHOT_RADIUS_UM = 16.0
CROSS_HALF_UM = 22.0
CROSS_COLOR = [190, 192, 200, 110]
# The velocity arrow is the eye's speed times this (s) long.
ARROW_S = 0.12
ARROW_COLOR = [150, 200, 255]
AXIS_COLOR = [90, 94, 104]
TICK_UM = 500
# The legend right of the frame; its labels are centred on their points.
LEGEND_GAP_UM = 200
LEGEND_STEP_UM = 260
LEGEND_TEXT_UM = 1500
# A label is drawn below its point: the text points sit this much higher.
LEGEND_TEXT_UP_UM = 110
LEGEND_WIDTH_UM = 3050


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
        if len(resumed) != 1:
            raise lm.LaserReplayError("laser resumed %d times, need 1" % len(resumed))
        self.resumed_spot = resumed[0]
        self.resumed = dict((n, a) for n, a, _ in self.pulses)[self.resumed_spot]
        self.done = rel(log["laser_done_ns"])
        self.start, self.end = -LEAD_NS, self.done + TAIL_NS
        if "none while the eye moved" not in log["done"]["text"]:
            raise lm.LaserReplayError("laser done: %s" % log["done"]["text"])
        self.killed = self.restart = None

    def rel(self, ns):
        return int(ns) - self.zero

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


class KillMove(Take):
    """relay B killed; the shutter timer closes; the eye moves unheard;
    relay B restarted; the pattern goes on."""

    scene = "kill-move"
    title = "relay B killed during the procedure (kill-move run 1, 2026-12-08)"

    def __init__(self, log, pose, faults):
        super().__init__(log, pose)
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
        if not 0 < self.kill_after <= self.killed:
            raise lm.LaserReplayError("fault mark %d ns, kill read %d ns after laser start"
                                      % (self.kill_after, self.killed))
        state, t = lm.restart_ns(log)
        self.restart_state, self.restart = state, rel(t)
        self.silence = lm.silence_close(log)
        self.close = rel(self.silence["close_ns"])
        if log["eye_cuts"]:
            raise lm.LaserReplayError("the eye's move cut a spot: %s" % log["eye_cuts"])
        self.check_order([("kill", self.killed), ("close", self.close), ("moved", self.moved),
                          ("steady", self.steady), ("restart", self.restart),
                          ("resumed", self.resumed), ("done", self.done)])
        if not self.killed <= self.close <= self.killed + log["limit_ns"]:
            raise lm.LaserReplayError("the timer closed %.1f ms after the kill"
                                      % ((self.close - self.killed) / 1e6))
        if "no eye movement reached the sink" not in log["done"]["text"]:
            raise lm.LaserReplayError("the eye's move reached the sink: %s"
                                      % log["done"]["text"])
        if self.allowed[1][0] < self.restart:
            raise lm.LaserReplayError("the laser was allowed again before relay B was back")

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

    def standing(self):
        return [(self.killed, self.restart, "relay B down: the laser waits for the network")]

    def events(self):
        return [(t, "relay B killed: dead by %+.1f ms, killed after %+.1f ms (guest clock "
                 "read before and after the kill, whole ms)"
                 % (self.killed / 1e6, self.kill_after / 1e6), "WARN")
                if (t, text) == (self.killed, "relay B killed") else (t, text, level)
                for t, text, level in super().events()]


class Drift(Take):
    """The eye drifts and the aim follows it; the eye jumps, the sink sees
    it move too fast and holds the laser; the pattern goes on at the eye's
    new place."""

    scene = "drift"
    title = "the eye drifts and jumps (drift run 1, 2026-12-09), no fault injected"
    note = ("In the 3D view the spots are drawn on the visible surface of the eye; the "
            "retina panel is to scale, in µm of the laser head's scanner.")

    def __init__(self, log, pose):
        super().__init__(log, pose)
        rel = self.rel
        model = log["eye_model"]
        if model is None:
            raise lm.LaserReplayError("scene drift needs the source's eye model line "
                                      "('source: eye model'); this run has none")
        if len(log["fast_holds"]) != 1:
            raise lm.LaserReplayError("scene drift needs one 'eye moving fast' close, the log "
                                      "has %d" % len(log["fast_holds"]))
        if log["silences"]:
            raise lm.LaserReplayError("scene drift: a silence closed the shutter: %s"
                                      % log["silences"])
        if self.states:
            raise lm.LaserReplayError("scene drift: the network state changed during the "
                                      "take: %s" % self.states)
        if rel(model["jump_start_ns"]) != self.moved:
            raise lm.LaserReplayError("the eye model's jump starts at %d, the eye moved at %d"
                                      % (model["jump_start_ns"], self.moved + self.zero))
        self.fast = log["fast_holds"][0]
        self.aim_error = log["aim_error"]
        self.eye_start = rel(model["start_ns"])
        self.jump_start = rel(model["jump_start_ns"])
        self.jump_end = self.jump_start + lm.EYE_JUMP_NS
        if self.eye_start < self.start:
            raise lm.LaserReplayError("the eye model starts %.1f ms before the take"
                                      % ((self.start - self.eye_start) / 1e6))
        self.cut_spot = None
        self.close = self.moved
        if log["eye_cuts"]:
            c = log["eye_cuts"][0]
            if len(log["eye_cuts"]) != 1 or log["cut"] != [c["spot"]]:
                raise lm.LaserReplayError("scene drift: spots cut %s, by the move %s"
                                          % (log["cut"], log["eye_cuts"]))
            self.cut_spot = c["spot"]
            _, a, b = self.pulses[self.cut_spot - 1]
            if not a < self.moved < b:
                raise lm.LaserReplayError("spot %02d (%d-%d) was not being fired when the eye "
                                          "moved (%d)" % (self.cut_spot, a, b, self.moved))
            self.close = b
        if self.resumed_spot != self.fast["spot"]:
            raise lm.LaserReplayError("held before spot %02d for fast motion, resumed at %02d"
                                      % (self.fast["spot"], self.resumed_spot))
        self.check_order([("moved", self.moved), ("close", self.close),
                          ("jump end", self.jump_end), ("steady", self.steady),
                          ("resumed", self.resumed), ("done", self.done)])

    def eye(self, t):
        """The model eye at replay time t, um (x, y)."""
        return lm.eye_at(self.log, t + self.zero)

    def velocity(self, t):
        return lm.eye_velocity(self.log, t + self.zero)

    def jump_um(self):
        return int(round(math.hypot(*self.log["eye_model"]["jump_um"])))

    def captions(self):
        m = self.log["eye_model"]
        e = self.aim_error
        return [
            self.lead_caption(),
            (0, "laser start: %d spots, %d ms each — the eye drifts %g µm/s; each spot is "
             "aimed at where the eye will be"
             % (self.log["started"]["spots"], self.log["started"]["pulse_ms"],
                m["drift_um_s"])),
            (self.close, "eye jumps %d µm: moving %d µm/s, over %d: shutter closed"
             % (self.jump_um(), self.fast["um_s"], self.fast["limit_um_s"])),
            (self.steady, "eye steady: aiming at the new position"),
            (self.resumed, "resumed at spot %02d" % self.resumed_spot),
            (self.done, "%s · aim error max %s µm (limit %d) · without tracking %s µm"
             % (self.done_caption(), e["max_um"], e["limit_um"], e["untracked_um"])),
        ]

    def standing(self):
        return [(self.close, self.steady, "waiting for the eye to be steady")]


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


def log_spots(take, spots, tip, side):
    """Colours of the 25 spots, the beam, the cut crosses; at every change.
    The spots ride on the eye's transform; the beam's end follows the eye."""
    changes = {take.start} | {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    beam_moves = {t for t in take.move_frames() if firing_at(take, t)}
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
            % (take.title, SLOWDOWN, take.note))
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
    take and every pulse edge and model edge."""
    out = set(range(take.start, take.end + 1, FRAME_NS))
    out |= {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    out |= {t for t in (take.eye_start, take.jump_start, take.jump_end)
            if take.start <= t <= take.end}
    return sorted(out | {take.end})


def retina_bounds(take):
    """(x0, x1, y0, y1) um: every ring over the take and every cross, plus
    RETINA_MARGIN_UM. Fixed for the whole take."""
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


def ring_radius(take):
    """A ring is the 50 um the aim must stay within (the laser script's limit)."""
    return float(take.aim_error["limit_um"])


def spot_color(take, n, t):
    _, a, b = take.pulses[n - 1]
    if t < a:
        return SPOT_WAITING
    if t < b:
        return SPOT_FIRING
    return SPOT_CUT if n in take.log["cut"] else SPOT_FULL


def log_retina_static(take, bounds):
    """The frame, the axes in um and the legend."""
    x0, x1, y0, y1 = bounds
    rr.log(RETINA + "/axes/frame", rr.LineStrips2D(
        [[scr(x0, y0), scr(x1, y0), scr(x1, y1), scr(x0, y1), scr(x0, y0)]],
        radii=[3.0], colors=[AXIS_COLOR]), static=True)
    ticks, pos, labels = [], [], []
    for v in range(int(math.ceil(x0 / TICK_UM)) * TICK_UM, int(x1) + 1, TICK_UM):
        ticks.append([scr(v, y0), scr(v, y0 + 40)])
        pos.append(scr(v, y0 - 45))
        labels.append("%d" % v)
    for v in range(int(math.ceil(y0 / TICK_UM)) * TICK_UM, int(y1) + 1, TICK_UM):
        if v - y0 < 150:
            continue  # its label would sit on the x axis's first label
        ticks.append([scr(x0, v), scr(x0 + 40, v)])
        pos.append(scr(x0 - 70, v))
        labels.append("%d" % v)
    pos += [scr((x0 + x1) / 2, y0 - 175), scr(x0 - 70, y1 + 60)]
    labels += ["x, µm (laser head's scanner)", "y, µm"]
    rr.log(RETINA + "/axes/ticks", rr.LineStrips2D(ticks, radii=[3.0],
                                                   colors=[AXIS_COLOR] * len(ticks)), static=True)
    rr.log(RETINA + "/axes/labels", rr.Points2D(pos, radii=[0.1] * len(pos),
                                                colors=[[170, 174, 184]] * len(pos),
                                                labels=labels, show_labels=True), static=True)
    # The legend, right of the frame (outside it, so nothing of the take
    # runs under it).
    lx, ly, step = x1 + LEGEND_GAP_UM, y1 - 150, LEGEND_STEP_UM
    r = ring_radius(take)
    rr.log(RETINA + "/legend/ring", rr.LineStrips2D(
        [ring(lx, ly, r * 0.8)], radii=[4.0], colors=[SPOT_FULL]), static=True)
    rr.log(RETINA + "/legend/shot", rr.Points2D(
        [scr(lx, ly - step)], radii=[SHOT_RADIUS_UM], colors=[SPOT_FULL]), static=True)
    c = (lx, ly - 2 * step)
    h = CROSS_HALF_UM
    rr.log(RETINA + "/legend/cross", rr.LineStrips2D(
        [[scr(c[0] - h, c[1] - h), scr(c[0] + h, c[1] + h)],
         [scr(c[0] - h, c[1] + h), scr(c[0] + h, c[1] - h)]],
        radii=[4.0], colors=[CROSS_COLOR] * 2), static=True)
    rr.log(RETINA + "/legend/text", rr.Points2D(
        [scr(lx + LEGEND_TEXT_UM, ly - k * step + LEGEND_TEXT_UP_UM) for k in range(3)],
        radii=[0.1] * 3,
        colors=[[200, 202, 210]] * 3,
        labels=["spot on the retina, %d µm ring (aim limit)" % int(r),
                "shot, where the laser was aimed",
                "without tracking"], show_labels=True), static=True)


def log_retina(take):
    """The retina as the laser head sees it: the rings ride on the model
    eye (a transform), the shots and the crosses appear at their pulse and
    then ride with the retina; the velocity arrow from the grid's centre."""
    r = ring_radius(take)
    rings = [ring(*spot_um(take, n), r) for n in range(1, lm.SPOTS + 1)]
    changes = {take.start} | {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses}
    fast = take.fast["limit_um_s"]
    # Where each shot and cross sits on the retina: its place in the
    # scanner at the start of its pulse, less the eye then.
    shot, cross = {}, {}
    for n, a, _ in take.pulses:
        ex, ey = take.eye(a)
        x, y = spot_um(take, n)
        ax, ay = take.log["aim"][n][2:]
        shot[n] = (x + ax - ex, y + ay - ey)
        cross[n] = (x - ex, y - ey)
    h = CROSS_HALF_UM
    x0, x1, y0, y1 = retina_bounds(take)
    speed_at = scr(x1 + LEGEND_GAP_UM + LEGEND_TEXT_UM,
                   y1 - 150 - 3 * LEGEND_STEP_UM + LEGEND_TEXT_UP_UM)
    for t in retina_frames(take):
        at(take, t)
        ex, ey = take.eye(t)
        rr.log(RETINA + "/eye", rr.Transform3D(translation=[ex, -ey, 0.0]))
        vx, vy = take.velocity(t)
        v = math.hypot(vx, vy)
        rr.log(RETINA + "/velocity", rr.Arrows2D(
            origins=[scr(ex, ey)] if v > 0 else [],
            vectors=[scr(vx * ARROW_S, vy * ARROW_S)] if v > 0 else [],
            radii=[7.0], colors=[ALERT_COLOR if v > fast else ARROW_COLOR], draw_order=40.0))
        # The speed as text in the legend, not on the rings.
        rr.log(RETINA + "/speed", rr.Points2D(
            [speed_at], radii=[0.1], colors=[ALERT_COLOR if v > fast else ARROW_COLOR],
            labels=["arrow: eye speed %.0f µm/s (model)%s"
                    % (v, ", over %d" % fast if v > fast else "")], show_labels=True))
        if t not in changes:
            continue
        rr.log(RETINA + "/eye/rings", rr.LineStrips2D(
            rings, radii=[4.0], colors=[spot_color(take, n, t) for n in range(1, lm.SPOTS + 1)],
            draw_order=10.0))
        on = [n for n, a, _ in take.pulses if a <= t]
        rr.log(RETINA + "/eye/shots", rr.Points2D(
            [scr(*shot[n]) for n in on], radii=[SHOT_RADIUS_UM] * len(on),
            colors=[spot_color(take, n, t) for n in on], draw_order=30.0))
        strips = []
        for n in on:
            x, y = cross[n]
            strips += [[scr(x - h, y - h), scr(x + h, y + h)],
                       [scr(x - h, y + h), scr(x + h, y - h)]]
        rr.log(RETINA + "/eye/untracked", rr.LineStrips2D(
            strips, radii=[4.0], colors=[CROSS_COLOR] * len(strips), draw_order=20.0))


def log_fixed_camera(close):
    """The close-up camera, one place for the whole take (no camera move)."""
    path = ROOT + "/camera"
    rr.log(path, rr.Pinhole(
        fov_y=math.radians(rp.FOV_Y_DEG), aspect_ratio=rp.CLOSEUP_ASPECT,
        camera_xyz=rr.ViewCoordinates.RUB, image_plane_distance=0.001,
        line_width=0.0), static=True)
    rot = np.column_stack([close["right"], close["up"], close["back"]])
    rr.log(path, rr.Transform3D(translation=close["position"].tolist(), mat3x3=rot),
           static=True)


def blueprint(take, eye, toward):
    u, a, b = eye_axes(toward)
    tilt = math.radians(SPOTS_VIEW_TILT_DEG)
    back = -math.cos(tilt) * u + math.sin(tilt) * b
    spots_cam = rrb.EyeControls3D(
        kind=rrb.Eye3DKind.Orbital,
        position=(np.array(eye) + back * SPOTS_VIEW_DISTANCE_MM).tolist(),
        look_target=eye, eye_up=b.tolist())
    main = rrb.Spatial3DView(
        name="laser head and eye", origin="/" + ROOT,
        eye_controls=rrb.EyeControls3D(tracking_entity="/%s/camera" % ROOT),
        background=[14, 15, 19], line_grid=False)
    spots = rrb.Spatial3DView(
        name="the 25 spots, seen from the laser head", origin="/" + ROOT,
        contents=["$origin/eye/**", "- $origin/eye/alert", "$origin/beam"],
        eye_controls=spots_cam, background=[14, 15, 19], line_grid=False)
    chain = rrb.Spatial2DView(
        name="signal path", origin="/chain",
        visual_bounds=rrb.VisualBounds2D(x_range=[-1.6, 11.2], y_range=[-0.9, 1.9]),
        background=[14, 15, 19])
    if take.scene == "drift":
        x0, x1, y0, y1 = retina_bounds(take)
        retina = rrb.Spatial2DView(
            name="retina, µm (laser head's view)", origin="/" + RETINA,
            visual_bounds=rrb.VisualBounds2D(x_range=[x0 - 250, x1 + LEGEND_WIDTH_UM],
                                             y_range=[-y1 - 120, -y0 + 430]),
            background=[14, 15, 19])
        closeup = rrb.Vertical(
            rrb.TextDocumentView(name="caption", origin="/caption", titlebar=False),
            rrb.Horizontal(retina, main, column_shares=[3, 2]),
            rrb.TextDocumentView(name="clock", origin="/clock", titlebar=False),
            row_shares=[4.8, 11, 1.4], name="close-up")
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
    if scene == "drift":
        return Drift(log, pose)
    if not faults_path:
        raise lm.LaserReplayError("scene kill-move needs --faults")
    return KillMove(log, pose, lm.parse_faults(faults_path))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scene", required=True, choices=("eye-moved", "kill-move", "drift"))
    ap.add_argument("--log", required=True)
    ap.add_argument("--faults", help="the run's fault marks (kill-move: late-faults.txt)")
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
    log_spots(take, spots, tip, side)
    log_eye_move(take, toward, eye, close, side)
    log_shutter(take, pts, close)
    log_chain(take)
    if take.scene == "drift":
        log_retina_static(take, retina_bounds(take))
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
