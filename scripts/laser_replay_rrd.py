"""Replay of one real laser procedure run as a Rerun recording.

    build/replay/venv/bin/python scripts/laser_replay_rrd.py \\
        --log replay/kept-laser/kill-move-01.txt \\
        --faults replay/kept-laser/late-faults.txt \\
        --pose build/replay/arm-replay-pose --out build/replay/laser-kill-move.rrd

The run: kill-move 1 of 2026-12-08 17:31 on the emulated QNX guest
(replay/kept-laser/README.md). The arm holds the laser head at the
treatment pose; 25 spots are fired one by one; relay B is killed on the
signal path; the eye moves while relay B is dead, so the sink never hears
it; the sink's shutter timer closes the laser when no word from the eye
tracker came for the URGENT deadline; the supervisor restarts relay B and
the pattern goes on. Everything drawn comes from the run log
(scripts/laser_replay_model.py), which is checked first; the arm pose is
the sink's own model (scripts/arm-replay-pose.c, mode "treat"), checked
against the logged rest distance (0.01 mm).

Drawing only, not journal data: the spots are drawn on the visible
surface of the eye (they are really on the retina); the eye's move is
drawn as a 1 mm shift sideways; sizes of spots, beam and indicator.

Two timelines. "replay": real time, integer ns of the guest clock, zero
at laser start. "video": screen time, real time slowed by the constants
below, segment by segment; every frame is logged on both, so a "video"
instant always shows a journal instant with its own real time.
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

# Screen time. The procedure is about 3.2 s of real time; the slowdowns
# make it about 46 s on screen.
# Before laser start the arm is already at rest (checked against the
# track); this part carries the camera move from the whole arm to the
# close-up.
LEAD_NS = 200_000_000
LEAD_SLOWDOWN = 20
# Pulses and pauses: a 20 ms pulse takes 0.3 s on screen.
NORMAL_SLOWDOWN = 15
# From one URGENT period before relay B is killed until the eye is
# steady again: the kill, the shutter timer, the eye's move.
SLOW_LEAD_NS = 20_000_000
EVENT_SLOWDOWN = 50
# From the eye steady again until the laser resumes: the supervisor holds
# relay B's restart (about 1.6 s here); nothing else changes.
WAIT_SLOWDOWN = 3
# After laser done the picture stays this long (screen time).
VIDEO_TAIL_NS = 2_000_000_000
# The clock is logged every FRAME_NS of real time and at every event.
FRAME_NS = 500_000
# The camera move, screen seconds.
DOLLY_S = (0.5, 3.5)

# Drawing.
CLOSEUP_WIDTH_MM = 46.0
SPOTS_VIEW_DISTANCE_MM = 5.0
SPOTS_VIEW_TILT_DEG = 12.0
EYE_SHIFT_MM = 1.0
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
STATE_COLOR = {"NORMAL": [70, 190, 120], "SAFE": [230, 120, 40],
               "RECOVERING": [230, 200, 60]}
ROOT = "laser/scene"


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


class Take:
    """The run log, checked, with everything the drawing needs in replay
    ns (zero at laser start)."""

    def __init__(self, log, pose, faults):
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
        (moved, steady), = lm.moves_of(log)
        self.moved, self.steady = rel(moved), rel(steady)
        # relay B is drawn dead from the time read right after the kill
        # (dead by then); the fault mark read just before the kill is the
        # earliest it can have died.
        self.killed = rel(log["killed_ns"])
        if "kill-relay-b" not in faults:
            raise lm.LaserReplayError("no kill-relay-b fault mark")
        self.kill_after = rel(faults["kill-relay-b"][0])
        if not 0 < self.kill_after <= self.killed:
            raise lm.LaserReplayError("fault mark %d ns, kill read %d ns after laser start"
                                      % (self.kill_after, self.killed))
        state, t = lm.restart_ns(log)
        self.restart_state, self.restart = state, rel(t)
        self.states = [(s, rel(t)) for s, t in log["states"] if rel(t) >= -LEAD_NS]
        self.state_before = [s for s, t in log["states"] if rel(t) < -LEAD_NS][-1]
        self.silence = lm.silence_close(log)
        self.close = rel(self.silence["close_ns"])
        resumed = log["resumed"]
        if len(resumed) != 1:
            raise lm.LaserReplayError("laser resumed %d times, need 1" % len(resumed))
        self.resumed_spot = resumed[0]
        self.resumed = dict((n, a) for n, a, _ in self.pulses)[self.resumed_spot]
        self.done = rel(log["laser_done_ns"])
        # The story the captions tell, checked here in the order it happens.
        order = [("kill", self.killed), ("close", self.close), ("moved", self.moved),
                 ("steady", self.steady), ("restart", self.restart),
                 ("resumed", self.resumed)]
        if [t for _, t in order] != sorted(t for _, t in order):
            raise lm.LaserReplayError("events out of the expected order: %s" % order)
        if not self.killed <= self.close <= self.killed + log["limit_ns"]:
            raise lm.LaserReplayError("the timer closed %.1f ms after the kill"
                                      % ((self.close - self.killed) / 1e6))
        if "no eye movement reached the sink" not in log["done"]["text"]:
            raise lm.LaserReplayError("the eye's move reached the sink: %s"
                                      % log["done"]["text"])
        if self.allowed[1][0] < self.restart:
            raise lm.LaserReplayError("the laser was allowed again before relay B was back")
        slow_from = self.killed - SLOW_LEAD_NS
        if slow_from <= 0:
            raise lm.LaserReplayError("relay B killed %d ns after laser start" % self.killed)
        self.clock = lm.VideoClock([(-LEAD_NS, LEAD_SLOWDOWN), (0, NORMAL_SLOWDOWN),
                                    (slow_from, EVENT_SLOWDOWN),
                                    (self.steady, WAIT_SLOWDOWN),
                                    (self.resumed, NORMAL_SLOWDOWN)], self.done)

    def rel(self, ns):
        return int(ns) - self.zero

    def video_ns(self, t):
        return self.clock.video_ns(t)

    def video_end_ns(self):
        return self.video_ns(self.done) + VIDEO_TAIL_NS

    def captions(self):
        """(t, caption) in time order; every number from the log."""
        st = self.log["started"]
        d = self.log["done"]
        s = self.silence
        close = ("no word from the eye tracker for %s ms → shutter closed by the QNX timer"
                 % s["age_ms"])
        if s["cut"]:
            close += " (spot %02d cut short)" % s["spot"]
        cut = (", %d full, %d cut short" % (d["full"], d["cut"])) if d["cut"] else ""
        return [
            (-LEAD_NS, "the arm holds the laser head %s mm from the eye, at rest"
             % self.log["treat_mm"]),
            (0, "laser start: %d spots, %d ms each" % (st["spots"], st["pulse_ms"])),
            (self.killed, "relay B killed"),
            (self.close, close),
            (self.moved, "eye moved — the message is lost with relay B"),
            (self.steady, "eye steady again; the shutter stays closed"),
            (self.restart, "relay B restarted by the supervisor"),
            (self.resumed, "resumed at spot %02d" % self.resumed_spot),
            (self.done, "done: %d/%d%s, none while the eye moved, every signal accounted for"
             % (d["full"] + d["cut"], d["spots"], cut)),
        ]

    def events(self):
        """(t, text, level) for the event log, with the network states."""
        ev = [(t, c, "WARN" if k in (2, 3, 4) else "INFO")
              for k, (t, c) in enumerate(self.captions())]
        ev[2] = (self.killed, "relay B killed: dead by %+.1f ms, killed after %+.1f ms "
                 "(guest clock read before and after the kill, whole ms)"
                 % (self.killed / 1e6, self.kill_after / 1e6), "WARN")
        ev += [(t, "sink network state %s" % s, "WARN" if s == "SAFE" else "INFO")
               for s, t in self.states]
        return sorted(ev, key=lambda e: e[0])


def at(take, t):
    rr.set_time(TIMELINE, duration=np.timedelta64(int(t), "ns"))
    rr.set_time(VIDEO_TIMELINE, duration=np.timedelta64(take.video_ns(t), "ns"))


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


def log_spots(take, spots, tip):
    """Colours of the 25 spots, the beam, the cut crosses; at every change."""
    changes = sorted({-LEAD_NS} | {a for _, a, _ in take.pulses} | {b for _, _, b in take.pulses})
    cut = set(take.log["cut"])
    pos = [spots[n] for n in range(1, lm.SPOTS + 1)]
    _, a, b = eye_axes(np.subtract(spots[13], tip))
    for t in changes:
        at(take, t)
        colors, firing, crosses = [], None, []
        for n, p0, p1 in take.pulses:
            if t < p0:
                colors.append(SPOT_WAITING)
            elif t < p1:
                colors.append(SPOT_FIRING)
                firing = n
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
        strips = [[tip, spots[firing]]] if firing else []
        rr.log(ROOT + "/beam", rr.LineStrips3D(strips, radii=[BEAM_RADIUS_MM],
                                               colors=[BEAM_COLOR]))


def log_eye_move(take, toward, eye):
    _, a, b = eye_axes(toward)
    for t, shift, label in ((-LEAD_NS, 0.0, []), (take.moved, EYE_SHIFT_MM, ["eye moved"]),
                            (take.steady, 0.0, [])):
        at(take, t)
        rr.log(ROOT + "/eye", rr.Transform3D(translation=(a * shift).tolist()))
        top = (np.array(eye) + b * (rp.EYE_RADIUS_MM + 1.5)).tolist()
        rr.log(ROOT + "/eye/mark", rr.Points3D([top] if label else [], radii=[0.01],
                                               labels=label, show_labels=True))


def log_shutter(take, pts, close):
    p = (np.array(pts[3]) - close["up"] * SHUTTER_BELOW_MM).tolist()
    marks = [(-LEAD_NS, False)]
    for a, b in take.allowed:
        marks += [(a, True), (b, False)]
    for t, on in marks:
        at(take, t)
        rr.log(ROOT + "/shutter", rr.Points3D(
            [p], radii=[SHUTTER_RADIUS_MM], colors=[ALLOWED_COLOR if on else CLOSED_COLOR],
            labels=["laser allowed" if on else "shutter closed"], show_labels=True))


CHAIN = ("source", "relay A", "relay B", "sink")


def log_chain(take):
    """The signal path as four boxes; relay B red while dead; the sink's state."""
    xs = [0.0, 3.2, 6.4, 9.6]
    marks = {-LEAD_NS, take.killed, take.restart} | {t for _, t in take.states}
    for t in sorted(marks):
        at(take, t)
        dead = take.killed <= t < take.restart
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
    # The two captions before this one, newest first.
    old = "  \n".join("· " + c for c in reversed(caps[:-1][-2:]))
    head = ("**Replay of a real run** on the emulated QNX guest: laser procedure, relay B "
            "killed during it (kill-move 1, 2026-12-08). Spots are drawn on the visible "
            "surface of the eye; really they are on the retina.")
    return "# %s\n\n%s\n\n%s" % (caps[-1], old, head)


def clock_text(take, t):
    slow = take.clock.slowdown(t)
    return ("# %+.1f ms · since laser start · real time from the journal · on screen ×%d slower"
            % (t / 1e6, slow))


def log_text(take):
    caps = take.captions()
    times = set(range(-LEAD_NS, take.done + 1, FRAME_NS)) | {t for t, _ in caps} | {take.done}
    times |= {t for _, t in take.states} | {a for _, a, _ in take.pulses} | \
        {b for _, _, b in take.pulses}
    for t in sorted(x for x in times if -LEAD_NS <= x <= take.done):
        at(take, t)
        rr.log("clock", rr.TextDocument(clock_text(take, t), media_type=rr.MediaType.MARKDOWN))
    for t, _ in caps:
        at(take, t)
        rr.log("caption", rr.TextDocument(caption_doc(take, t),
                                          media_type=rr.MediaType.MARKDOWN))
    for t, text, level in take.events():
        at(take, t)
        rr.log("events", rr.TextLog(text, level=level))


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
        contents=["$origin/eye/**", "$origin/beam"], eye_controls=spots_cam,
        background=[14, 15, 19], line_grid=False)
    chain = rrb.Spatial2DView(
        name="signal path", origin="/chain",
        visual_bounds=rrb.VisualBounds2D(x_range=[-1.6, 11.2], y_range=[-0.9, 1.9]),
        background=[14, 15, 19])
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
                          min=0, max=take.video_end_ns())),
        rrb.BlueprintPanel(state="collapsed"),
        rrb.SelectionPanel(state="collapsed"),
        collapse_panels=False,
    )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--log", required=True)
    ap.add_argument("--faults", required=True,
                    help="the run's fault marks (late-faults.txt from the guest)")
    ap.add_argument("--pose", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    log = lm.parse_log(a.log)
    pose = treat_pose(a.pose)
    take = Take(log, pose, lm.parse_faults(a.faults))

    pts = rp.arm_points(pose["joints"])
    eye = rp.mm(pose["eye_point"])
    tip = pts[3]
    toward = [eye[0] - tip[0], eye[1] - tip[1], 0.0]
    tool_dir = np.subtract(pts[2], pts[3]).tolist()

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
    over = rp.overview_frame(close, rp.whole_arm_points(eye, [pose["joints"]]))
    rp.log_camera(over, close, paths=[ROOT + "/camera"], dolly_s=DOLLY_S)

    spots = spot_points(take, eye, toward)
    log_spots(take, spots, tip)
    log_eye_move(take, toward, eye)
    log_shutter(take, pts, close)
    log_chain(take)
    log_text(take)
    rr.disconnect()

    print("laser replay: treatment pose %.3f mm from the eye (log %s mm); "
          "%d spots, %d full, %d cut"
          % (pose["eye_um"] / 1000.0, log["treat_mm"], lm.SPOTS, log["done"]["full"],
             log["done"]["cut"]))
    for t, c in take.captions():
        print("  %+10.3f ms  video %7.3f s  %s" % (t / 1e6, take.video_ns(t) / 1e9, c))
    print("take %.3f s on screen (procedure %.3f s real, %.3f s on screen)"
          % (take.video_end_ns() / 1e9, take.done / 1e9,
             (take.video_ns(take.done) - take.video_ns(0)) / 1e9))
    print("wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except lm.LaserReplayError as e:
        print("laser_replay_rrd: FAIL: %s" % e, file=sys.stderr)
        sys.exit(1)
