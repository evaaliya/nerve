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
at laser start. "video": screen time, exactly SLOWDOWN times the real
time, for every frame of the take (no other factor, no skip); every frame
is logged on both, and check_one_speed() fails the build otherwise. The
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
LEAD_NS = 200_000_000
# And ends this much real time after laser done.
TAIL_NS = 150_000_000
# The clock is logged every FRAME_NS of real time and at every event.
FRAME_NS = 500_000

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
        self.start, self.end = -LEAD_NS, self.done + TAIL_NS

    def rel(self, ns):
        return int(ns) - self.zero

    def video_ns(self, t):
        return video_ns(t)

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


def video_ns(t):
    """Screen time of real time t (both ns, zero at laser start)."""
    return SLOWDOWN * int(t)


# Every (replay, video) pair logged, for check_one_speed().
FRAMES = []


def at(take, t):
    t = int(t)
    if not take.start <= t <= take.end:
        raise lm.LaserReplayError("%d ns is outside the take" % t)
    v = video_ns(t)
    FRAMES.append((t, v))
    rr.set_time(TIMELINE, duration=np.timedelta64(t, "ns"))
    rr.set_time(VIDEO_TIMELINE, duration=np.timedelta64(v, "ns"))


def check_one_speed(frames):
    """Every frame on screen time = real time x SLOWDOWN, exactly."""
    if not frames:
        raise lm.LaserReplayError("no frames logged")
    for t, v in frames:
        if v != SLOWDOWN * t:
            raise lm.LaserReplayError("frame at %d ns real is at %d ns on screen, "
                                      "not %d x" % (t, v, SLOWDOWN))
    return len(frames)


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
    for t, _ in caps:
        at(take, t)
        rr.log("caption", rr.TextDocument(caption_doc(take, t),
                                          media_type=rr.MediaType.MARKDOWN))
    for t, text, level in take.events():
        at(take, t)
        rr.log("events", rr.TextLog(text, level=level))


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
                          min=video_ns(take.start), max=video_ns(take.end))),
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
    log_fixed_camera(close)

    spots = spot_points(take, eye, toward)
    log_spots(take, spots, tip)
    log_eye_move(take, toward, eye)
    log_shutter(take, pts, close)
    log_chain(take)
    log_text(take)
    rr.disconnect()
    frames = check_one_speed(FRAMES)

    print("laser replay: treatment pose %.3f mm from the eye (log %s mm); "
          "%d spots, %d full, %d cut"
          % (pose["eye_um"] / 1000.0, log["treat_mm"], lm.SPOTS, log["done"]["full"],
             log["done"]["cut"]))
    for t, c in take.captions():
        print("  %+10.3f ms  video %7.3f s  %s" % (t / 1e6, take.video_ns(t) / 1e9, c))
    print("one speed: %d frames, every one on screen at real time x %d"
          % (frames, SLOWDOWN))
    print("take %.3f s real, %.3f s on screen (procedure %.3f s real, %.3f s on screen)"
          % ((take.end - take.start) / 1e9, (video_ns(take.end) - video_ns(take.start)) / 1e9,
             take.done / 1e9, video_ns(take.done) / 1e9))
    print("wrote %s" % a.out)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except lm.LaserReplayError as e:
        print("laser_replay_rrd: FAIL: %s" % e, file=sys.stderr)
        sys.exit(1)
