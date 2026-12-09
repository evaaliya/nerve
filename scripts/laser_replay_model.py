"""Replay data for the laser procedure video, without Rerun (standard library only).

Reads one kept run log of the laser procedure (replay/kept-laser/), takes
the lines the replay needs, and checks them before anything is drawn:
every spot 1..25 accounted for once (fired in full, or cut by the
shutter); 25 pulse intervals; every pulse inside an interval in which the
laser was allowed to fire; no pulse and no allowed interval between the
moment the eye moved and the moment it was steady again (the source's
own event times, one guest clock with the sink's); "unaccounted 0".
One exception, and only when the sink says so: the pulse that was
running when the eye moved and that the sink cut with "eye moved" may
reach past the move, by the exposure the sink logged and less than the
URGENT deadline; the allowed interval it was in ends where it ends.
When the source printed its eye model (the drift modes), the aim error
of every full pulse is computed again from that model and the sink's aim
line, by the rule the laser script uses, and must agree with the
script's "laser: aim error" lines to 0.1 um; so must the error without
tracking.
scripts/laser_replay_rrd.py turns the result into a .rrd.

Time: integer ns of the guest's CLOCK_MONOTONIC as the journal prints
them; the replay's zero is "laser start" (the start of the first pulse).
Some lines carry whole ms of the same clock only ("sink: state X at N ms",
"laser: killed relay-b at_ms N"); they are used as N * 1e6 ns.
"""

import math
import re

SPOTS = 25
# The eye's jump takes this long (src/common/eye_model.h, EYE_JUMP_NS).
EYE_JUMP_NS = 300_000_000
# The aim error from the log and from the model agree to this (um).
AIM_TOLERANCE_UM = 0.1


class LaserReplayError(Exception):
    """The journal does not hold what the replay shows; nothing is drawn."""


def sections(lines):
    """{header: [lines]} by the "--- name ---" headers of a run log; the
    lines before the first header are under ""."""
    out = {"": []}
    name = ""
    for line in lines:
        m = re.match(r"^--- (.+) ---$", line)
        if m:
            name = m.group(1)
            out.setdefault(name, [])
            continue
        out[name].append(line)
    return out


def _one(lines, pattern, what):
    found = [m for m in (re.match(pattern, l) for l in lines) if m]
    if len(found) != 1:
        raise LaserReplayError("%d lines of %s, need 1" % (len(found), what))
    return found[0]


def _intervals(text):
    """"01:a-b 02:c-d" -> [(1, a, b), (2, c, d)]."""
    return [(int(n), int(a), int(b))
            for n, a, b in re.findall(r"\b(\d+):(\d+)-(\d+)\b", text)]


def parse_lines(lines):
    """The lines of a laser run log the replay needs."""
    sec = sections(lines)
    sink = sec.get("sink", [])
    source = sec.get("source", [])
    supervisor = sec.get("supervisor", [])
    top = sec[""]
    if not sink:
        raise LaserReplayError("no sink section in the log")
    log = {}

    m = _one(sink, r"^sink: laser started: (\d+) spots, (\d+) x (\d+), (\d+) um apart, "
                   r"pulse (\d+) ms, pause (\d+) ms$", "laser started")
    log["started"] = {"spots": int(m.group(1)), "grid": int(m.group(2)),
                      "spacing_um": int(m.group(4)), "pulse_ms": int(m.group(5)),
                      "pause_ms": int(m.group(6))}

    log["fired"] = {}
    log["cut"] = []
    log["eye_cuts"] = []
    log["silences"] = []
    log["resumed"] = []
    log["fast_holds"] = []
    for line in sink:
        m = re.match(r"^sink: laser spot (\d+) fired \(x (-?\d+) um, y (-?\d+) um\)$", line)
        if m:
            n = int(m.group(1))
            if n in log["fired"]:
                raise LaserReplayError("spot %02d fired twice" % n)
            log["fired"][n] = (int(m.group(2)), int(m.group(3)))
            continue
        m = re.match(r"^sink: laser shutter closed during spot (\d+): (.*)$", line)
        if m:
            log["cut"].append(int(m.group(1)))
        m = re.match(r"^sink: laser shutter closed during spot (\d+): eye moved, exposure "
                     r"after the move ([0-9.]+) ms \(limit (\d+) ms\)$", line)
        if m:
            log["eye_cuts"].append({"spot": int(m.group(1)), "exposure_ms": m.group(2),
                                    "limit_ms": int(m.group(3))})
            continue
        m = re.match(r"^sink: laser (?:held before|shutter closed during) spot (\d+): "
                     r"no word from the eye tracker for ([0-9.]+) ms \(limit (\d+) ms\), "
                     r"closed by the (shutter timer|model step)$", line)
        if m:
            log["silences"].append({"spot": int(m.group(1)), "age_ms": m.group(2),
                                    "limit_ms": int(m.group(3)), "by": m.group(4),
                                    "cut": "during" in line})
            continue
        m = re.match(r"^sink: laser held before spot (\d+): eye moving fast, (\d+) um/s "
                     r"\(limit (\d+) um/s\)$", line)
        if m:
            log["fast_holds"].append({"spot": int(m.group(1)), "um_s": int(m.group(2)),
                                      "limit_um_s": int(m.group(3))})
            continue
        m = re.match(r"^sink: laser resumed at spot (\d+)$", line)
        if m:
            log["resumed"].append(int(m.group(1)))

    m = _one(sink, r"^sink: laser pulses limit_ns (\d+) (.*)$", "laser pulses")
    log["limit_ns"] = int(m.group(1))
    log["pulses"] = _intervals(m.group(2))
    m = _one(sink, r"^sink: laser allowed limit_ns (\d+) (.*)$", "laser allowed")
    log["allowed"] = [(a, b) for _, a, b in _intervals(m.group(2))]
    m = _one(sink, r"^sink: shutter timer closes laser_start_ns (\d+) laser_done_ns (\d+) "
                   r"last_urgent_issued_ns (\d+) ?(.*)$", "shutter timer closes")
    log["laser_start_ns"] = int(m.group(1))
    log["laser_done_ns"] = int(m.group(2))
    log["closes"] = [(int(c), int(i))
                     for c, i in re.findall(r"\b\d+:(\d+)/(\d+)\b", m.group(4))]
    m = _one(sink, r"^sink: laser done: (\d+) spots, (\d+) full, (\d+) cut, (.*)$", "laser done")
    log["done"] = {"spots": int(m.group(1)), "full": int(m.group(2)),
                   "cut": int(m.group(3)), "text": m.group(4)}
    m = _one(sink, r"^sink: unaccounted (\d+)$", "unaccounted")
    log["unaccounted"] = int(m.group(1))
    log["states"] = [(s, int(ms) * 1_000_000) for s, ms in
                     (re.match(r"^sink: state (\w+) at (\d+) ms$", l).groups()
                      for l in sink if re.match(r"^sink: state \w+ at \d+ ms$", l))]

    m = _one(sink, r"^sink: arm-track start_ns (\d+) step_ns (\d+) samples (\d+) ", "arm-track")
    track = {"start_ns": int(m.group(1)), "step_ns": int(m.group(2)),
             "samples": int(m.group(3)), "um": []}
    for line in sink:
        m = re.match(r"^sink: arm-track-um (\d+) (.*)$", line)
        if m:
            if int(m.group(1)) != len(track["um"]):
                raise LaserReplayError("arm-track-um line at %s, expected %d"
                                       % (m.group(1), len(track["um"])))
            track["um"].extend(int(v) for v in m.group(2).split())
    if len(track["um"]) != track["samples"]:
        raise LaserReplayError("arm-track has %d samples, the line says %d"
                               % (len(track["um"]), track["samples"]))
    log["track"] = track
    # The arm comes to rest there once before the pattern, and again
    # after a stop; the replay draws the first.
    rests = [m for m in (re.match(r"^sink: arm at the treatment pose, ([0-9.]+) mm from "
                                  r"the eye, at rest$", l) for l in sink) if m]
    if not rests:
        raise LaserReplayError("no 'arm at the treatment pose' line")
    log["treat_mm"] = rests[0].group(1)

    def events(name):
        return [int(m.group(1)) for m in
                (re.match(r"^source: %s event_ns (\d+) " % name, l) for l in source) if m]

    log["person_in"] = events("person-in")
    log["person_out"] = events("person-out")

    # The eye model (drift modes only) and where each pulse was aimed.
    models = [m for m in (re.match(
        r"^source: eye model drift_um_s ([0-9.]+) angle_deg (-?[0-9.]+) start_ns (\d+) "
        r"jump_um (-?\d+) (-?\d+) jump_start_ns (-?\d+)$", l) for l in source) if m]
    if len(models) > 1:
        raise LaserReplayError("%d lines of eye model, need at most 1" % len(models))
    log["eye_model"] = None
    if models:
        m = models[0]
        log["eye_model"] = {"drift_um_s": float(m.group(1)), "angle_deg": float(m.group(2)),
                            "start_ns": int(m.group(3)),
                            "jump_um": (int(m.group(4)), int(m.group(5))),
                            "jump_start_ns": int(m.group(6))}
    aims = [m for m in (re.match(r"^sink: laser aim (.*)$", l) for l in sink) if m]
    if len(aims) > 1:
        raise LaserReplayError("%d lines of laser aim, need at most 1" % len(aims))
    log["aim"] = {}
    if aims:
        for n, a, b, x, y in re.findall(r"\b(\d+):(\d+)-(\d+):(-?\d+),(-?\d+)\b",
                                        aims[0].group(1)):
            if int(n) in log["aim"]:
                raise LaserReplayError("spot %s aimed twice" % n)
            log["aim"][int(n)] = (int(a), int(b), int(x), int(y))
    laser = sec.get("laser", [])
    log["aim_error"] = None
    found = [m for m in (re.match(r"^laser: aim error max ([0-9.]+) um \(limit (\d+)\)$", l)
                         for l in laser) if m]
    if found:
        m = _one(laser, r"^laser: aim error max ([0-9.]+) um \(limit (\d+)\)$", "aim error")
        u = _one(laser, r"^laser: aim error without tracking max ([0-9.]+) um$",
                 "aim error without tracking")
        log["aim_error"] = {"max_um": m.group(1), "limit_um": int(m.group(2)),
                            "untracked_um": u.group(1)}

    kills = [int(m.group(1)) for m in
             (re.match(r"^laser: killed relay-b at_ms (\d+)$", l) for l in top) if m]
    log["killed_ns"] = kills[0] * 1_000_000 if len(kills) == 1 else None
    log["restarted"] = sum(1 for l in supervisor
                           if l.startswith("supervisor: restarted relay-b "))
    return log


def parse_log(path):
    with open(path, encoding="utf-8") as f:
        return parse_lines(f.read().splitlines())


def parse_faults(path):
    """The fault marks of the run (qnx-late-check.sh fault-begin/fault-end,
    guest CLOCK_MONOTONIC ms): {name: (begin_ns, end_ns)}. The begin mark
    is read just before relay B is killed."""
    marks = {}
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            m = re.match(r"^(begin|end) (\S+) (\d+)$", line)
            if not m:
                raise LaserReplayError("fault mark line: %r" % line)
            marks.setdefault(m.group(2), {})[m.group(1)] = int(m.group(3)) * 1_000_000
    out = {}
    for name, be in marks.items():
        if set(be) != {"begin", "end"} or be["begin"] > be["end"]:
            raise LaserReplayError("fault %s marks: %s" % (name, be))
        out[name] = (be["begin"], be["end"])
    return out


def grid_xy(n, started):
    """Spot n (1-based) of the pattern: rows from the top, left to right,
    spacing_um apart, centred on the eye point. The rule the fired lines
    follow; check() tests it on every fired spot before the replay uses it
    for a cut spot (a cut spot has no "fired" line with its place)."""
    g = started["grid"]
    mid = (g - 1) // 2
    i = n - 1
    return ((i % g - mid) * started["spacing_um"], (mid - i // g) * started["spacing_um"])


def check(log):
    """The replay's own checks; raises LaserReplayError on the first that fails."""
    st = log["started"]
    if st["spots"] != SPOTS or st["grid"] * st["grid"] != SPOTS:
        raise LaserReplayError("the pattern is %d spots, %d x %d; the replay draws %d"
                               % (st["spots"], st["grid"], st["grid"], SPOTS))
    fired, cut = set(log["fired"]), set(log["cut"])
    if len(cut) != len(log["cut"]):
        raise LaserReplayError("a spot was cut twice: %s" % log["cut"])
    if fired & cut:
        raise LaserReplayError("spots both fired and cut: %s" % sorted(fired & cut))
    if fired | cut != set(range(1, SPOTS + 1)) or len(fired) + len(cut) != SPOTS:
        raise LaserReplayError("spots fired %d and cut %d, need each of 1..%d once"
                               % (len(fired), len(cut), SPOTS))
    if (log["done"]["full"], log["done"]["cut"]) != (len(fired), len(cut)):
        raise LaserReplayError("laser done says %d full, %d cut; the lines give %d, %d"
                               % (log["done"]["full"], log["done"]["cut"], len(fired), len(cut)))
    for n, xy in log["fired"].items():
        if grid_xy(n, st) != xy:
            raise LaserReplayError("spot %02d at %s, the grid rule gives %s"
                                   % (n, xy, grid_xy(n, st)))

    pulses = log["pulses"]
    if [p[0] for p in pulses] != list(range(1, SPOTS + 1)):
        raise LaserReplayError("%d pulse intervals, need %d in spot order"
                               % (len(pulses), SPOTS))
    pulse_ns = st["pulse_ms"] * 1_000_000
    for n, a, b in pulses:
        length = b - a
        if n in fired and length != pulse_ns:
            raise LaserReplayError("spot %02d fired in full, its pulse is %d ns" % (n, length))
        if n in cut and not 0 < length < pulse_ns:
            raise LaserReplayError("spot %02d cut, its pulse is %d ns" % (n, length))
        if not any(lo <= a and b <= hi for lo, hi in log["allowed"]):
            raise LaserReplayError("pulse %02d (%d-%d) is not inside an allowed interval"
                                   % (n, a, b))
    if pulses[0][1] != log["laser_start_ns"]:
        raise LaserReplayError("the first pulse starts at %d, laser start is %d"
                               % (pulses[0][1], log["laser_start_ns"]))

    moves = moves_of(log)
    if not moves:
        raise LaserReplayError("the source told no eye movement")
    for t0, t1 in moves:
        cut_end = None
        for n, a, b in pulses:
            if a < t1 and t0 < b:
                if not cut_by_the_move(log, n, a, b, t0):
                    raise LaserReplayError("pulse %02d (%d-%d) while the eye moved (%d-%d)"
                                           % (n, a, b, t0, t1))
                cut_end = b
        for a, b in log["allowed"]:
            if a < t1 and t0 < b and not (a < t0 and b == cut_end):
                raise LaserReplayError("laser allowed (%d-%d) while the eye moved (%d-%d)"
                                       % (a, b, t0, t1))
    if log["unaccounted"] != 0:
        raise LaserReplayError("unaccounted %d, need 0" % log["unaccounted"])
    if log.get("eye_model"):
        check_aim(log)
    return True


def eye_at(log, t):
    """Where the source's model eye is at guest time t (ns), um: (x, y).
    The same rule as src/common/eye_model.c: a constant drift from
    start_ns, plus the jump spread evenly over EYE_JUMP_NS from
    jump_start_ns (none when jump_start_ns < 0)."""
    m = log["eye_model"]
    if m is None:
        raise LaserReplayError("the source told no eye model")
    if t <= m["start_ns"]:
        return (0.0, 0.0)
    s = (t - m["start_ns"]) / 1e9
    a = m["angle_deg"] * math.pi / 180.0
    f = jump_done(m, t)
    dx, dy = m["jump_um"]
    return (m["drift_um_s"] * s * math.cos(a) + f * dx,
            m["drift_um_s"] * s * math.sin(a) + f * dy)


def jump_done(m, t):
    """How much of the jump is done at t, 0..1."""
    tj = m["jump_start_ns"]
    if tj < 0 or t <= tj:
        return 0.0
    if t >= tj + EYE_JUMP_NS:
        return 1.0
    return (t - tj) / EYE_JUMP_NS


def eye_velocity(log, t):
    """The model eye's velocity at t, um/s: (vx, vy); the same rule as
    eye_model_speed() in src/common/eye_model.c."""
    m = log["eye_model"]
    if m is None or t < m["start_ns"]:
        return (0.0, 0.0)
    a = m["angle_deg"] * math.pi / 180.0
    vx = m["drift_um_s"] * math.cos(a)
    vy = m["drift_um_s"] * math.sin(a)
    tj = m["jump_start_ns"]
    if tj >= 0 and tj <= t < tj + EYE_JUMP_NS:
        vx += m["jump_um"][0] / (EYE_JUMP_NS / 1e9)
        vy += m["jump_um"][1] / (EYE_JUMP_NS / 1e9)
    return (vx, vy)


def aim_errors(log):
    """(largest |aim - eye|, largest |eye|) over the full pulses, um, by
    the laser script's rule: the eye moves in straight pieces, so over a
    pulse the largest distance to its fixed aim is at the pulse's ends or
    where the jump begins or ends inside it."""
    m = log["eye_model"]
    pulse_ns = log["started"]["pulse_ms"] * 1_000_000
    tj = m["jump_start_ns"]
    err = untracked = 0.0
    full = 0
    for n in sorted(log["aim"]):
        a, b, x, y = log["aim"][n]
        if b - a < pulse_ns:
            continue
        full += 1
        times = [a, b] + [t for t in (tj, tj + EYE_JUMP_NS) if tj >= 0 and a < t < b]
        for t in times:
            ex, ey = eye_at(log, t)
            err = max(err, math.hypot(x - ex, y - ey))
            untracked = max(untracked, math.hypot(ex, ey))
    return err, untracked, full


def check_aim(log):
    """The aim line covers the same pulses as the pulses line, and the
    aim error and the error without tracking computed here from the
    source's model agree with the laser script's lines (to 0.1 um)."""
    pulses = {n: (a, b) for n, a, b in log["pulses"]}
    aimed = {n: (a, b) for n, (a, b, _, _) in log["aim"].items()}
    if aimed != pulses:
        raise LaserReplayError("the aim line has %d pulses, not the pulses line's %d (or other "
                               "times)" % (len(aimed), len(pulses)))
    if log["aim_error"] is None:
        raise LaserReplayError("an eye model but no 'laser: aim error' lines")
    err, untracked, full = aim_errors(log)
    if full != log["done"]["full"]:
        raise LaserReplayError("%d full pulses in the aim line, laser done says %d"
                               % (full, log["done"]["full"]))
    logged = log["aim_error"]
    if abs(err - float(logged["max_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("aim error from the model %.2f um, the log says %s um"
                               % (err, logged["max_um"]))
    if abs(untracked - float(logged["untracked_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("aim error without tracking from the model %.2f um, the log "
                               "says %s um" % (untracked, logged["untracked_um"]))
    return err, untracked


def cut_by_the_move(log, n, a, b, t0):
    """Pulse n (a-b) was running when the eye moved at t0, the sink cut it
    with "eye moved", and it ran on after t0 by the exposure the sink
    logged (to its 0.1 ms) and less than the URGENT deadline."""
    for c in log["eye_cuts"]:
        if c["spot"] == n and a < t0 < b:
            after = b - t0
            return ("%.1f" % (after / 1e6) == c["exposure_ms"] and
                    after < c["limit_ms"] * 1_000_000 and after < log["limit_ns"])
    return False


def moves_of(log):
    """[(eye moved, eye steady)] from the source's event times."""
    out = []
    for t0 in log["person_in"]:
        later = [t for t in log["person_out"] if t > t0]
        if not later:
            raise LaserReplayError("eye moved at %d and never steady" % t0)
        out.append((t0, min(later)))
    return out


def rest_ns(log, treat_um):
    """When the arm came to rest at the treatment pose: the first sample of
    the track from which the distance stays treat_um."""
    tr = log["track"]
    um = tr["um"]
    i = len(um)
    while i > 0 and um[i - 1] == treat_um:
        i -= 1
    if i == len(um):
        raise LaserReplayError("the track does not end at %d um" % treat_um)
    return tr["start_ns"] + i * tr["step_ns"]


def restart_ns(log):
    """relay B back: the supervisor's restart line has no time, so the
    first sink state after the kill that is not SAFE (RECOVERING)."""
    if log["killed_ns"] is None:
        raise LaserReplayError("no 'laser: killed relay-b at_ms' line")
    if log["restarted"] != 1:
        raise LaserReplayError("relay-b restarted %d times, need 1" % log["restarted"])
    after = [(s, t) for s, t in log["states"] if t > log["killed_ns"] and s != "SAFE"]
    if not after:
        raise LaserReplayError("no sink state after the kill")
    return after[0]


def silence_close(log):
    """The one shutter-timer close inside the pattern and its line."""
    inside = [(c, i) for c, i in log["closes"]
              if log["laser_start_ns"] <= c <= log["laser_done_ns"]]
    if len(inside) != 1 or len(log["silences"]) != 1:
        raise LaserReplayError("%d timer closes inside the pattern and %d silence lines, need 1"
                               % (len(inside), len(log["silences"])))
    s = dict(log["silences"][0])
    if s["by"] != "shutter timer":
        raise LaserReplayError("the silence was closed by the %s" % s["by"])
    s["close_ns"], s["newest_urgent_ns"] = inside[0]
    return s


def check_one_speed(frames, slowdown):
    """frames: (real ns, screen ns) of every frame logged. Each must be on
    screen at exactly slowdown times its real time: one speed for the
    whole take, no other factor and no skip."""
    if not frames:
        raise LaserReplayError("no frames logged")
    for t, v in frames:
        if v != slowdown * t:
            raise LaserReplayError("frame at %d ns real is at %d ns on screen, not %d x"
                                   % (t, v, slowdown))
    return len(frames)
