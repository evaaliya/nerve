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
A second exception, also only when the sink says so: when no pulse was
running, the allowed interval may end after the move by the "shutter
forbidden" time the sink logged (to its 0.1 ms), less than the deadline.
When the source printed its eye model (the shake modes: tremor, wandering
drift, microsaccades and the "eye moved" saccade, every event of it in
the log), the eye is computed again from those lines with the formulas
of src/common/eye_model.c, every 0.1 ms over every full pulse, against
the aim the sink held then (its aim lines, one per spot, every update).
The largest miss, the largest miss without tracking, the number of
moving shots and the largest miss over them must agree with the laser
script's "laser:" lines (to 0.1 um, the count exactly).
In the shake-kill mode the miss of the first 3 full pulses from the first
pulse after the silence close must agree with the script's line
"after the restart, first 3 shots off by max" (after_restart); in the
shake-blink mode the blink is checked against the sink's gate and pulses
(blink_of), and the miss of the first 3 full pulses after the blink must
agree with "after the blink, first 3 shots off by max" (after_blink).
scripts/laser_replay_rrd.py turns the result into a .rrd.

Time: integer ns of the guest's CLOCK_MONOTONIC as the journal prints
them; the replay's zero is "laser start" (the start of the first pulse).
Some lines carry whole ms of the same clock only ("sink: state X at N ms",
"laser: killed relay-b at_ms N"); they are used as N * 1e6 ns.
"""

import bisect
import math
import re

SPOTS = 25
# The aim error from the log and from the model agree to this (um).
AIM_TOLERANCE_UM = 0.1
# The laser script's aim check (scripts/qnx-laser.sh): the eye every
# 0.1 ms over a full pulse; a moving shot has at least 20 of those
# samples (2 ms) with the eye faster than 1000 um/s.
AIM_STEP_NS = 100_000
MOVING_UM_S = 1000.0
MOVING_SAMPLES = 20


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
    log["eye_moved"] = []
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
        m = re.match(r"^sink: laser (held before|shutter closed during) spot (\d+): eye moving "
                     r"fast, expected miss ([0-9.]+) um \(limit (\d+) um\), (\d+) um/s$", line)
        if m:
            log["fast_holds"].append({"spot": int(m.group(2)), "miss_um": m.group(3),
                                      "limit_um": int(m.group(4)), "um_s": int(m.group(5)),
                                      "cut": m.group(1) != "held before"})
            continue
        m = re.match(r"^sink: laser eye moved: URGENT issued→arrived ([0-9.]+) ms, shutter "
                     r"forbidden ([0-9.]+) ms after the move \(limit (\d+) ms\)$", line)
        if m:
            log["eye_moved"].append({"delay_ms": m.group(1), "forbidden_ms": m.group(2),
                                     "limit_ms": int(m.group(3))})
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

    # The eye model (the shake modes print it) and every aim of each pulse.
    _parse_eye_model(log, source)
    log["aim"] = {}
    for line in sink:
        m = re.match(r"^sink: laser aim (\d+): (.*)$", line)
        if not m:
            continue
        n = int(m.group(1))
        if n in log["aim"]:
            raise LaserReplayError("spot %02d has two aim lines" % n)
        words = m.group(2).split()
        ups = [re.match(r"^(\d+):(-?\d+),(-?\d+)$", w) for w in words]
        if not ups or not all(ups):
            raise LaserReplayError("aim line of spot %02d: %r" % (n, m.group(2)[:80]))
        log["aim"][n] = [(int(u.group(1)), int(u.group(2)), int(u.group(3))) for u in ups]
        if [t for t, _, _ in log["aim"][n]] != sorted(t for t, _, _ in log["aim"][n]):
            raise LaserReplayError("aim updates of spot %02d out of time order" % n)
    log["aim_kept"] = None
    m = [m for m in (re.match(r"^sink: laser aim updates not kept (\d+) \(at most \d+ per "
                              r"spot\), lost from the receive thread (\d+)$", l)
                     for l in sink) if m]
    if m:
        log["aim_kept"] = (int(m[0].group(1)), int(m[0].group(2)))
    laser = sec.get("laser", [])
    log["aim_error"] = None
    found = [m for m in (re.match(r"^laser: aim error max ([0-9.]+) um \(limit (\d+)\)$", l)
                         for l in laser) if m]
    if found:
        m = _one(laser, r"^laser: aim error max ([0-9.]+) um \(limit (\d+)\)$", "aim error")
        u = _one(laser, r"^laser: aim error without tracking max ([0-9.]+) um$",
                 "aim error without tracking")
        v = _one(laser, r"^laser: moving shots (\d+) \(full pulses with at least 2 ms of the "
                        r"eye over 1000 um/s\), aim error max over them ([0-9.]+|none) um$",
                 "moving shots")
        log["aim_error"] = {"max_um": m.group(1), "limit_um": int(m.group(2)),
                            "untracked_um": u.group(1), "moving_shots": int(v.group(1)),
                            "moving_um": v.group(2)}

    # Mode shake-kill: the first pulse after the silence close, and the
    # miss of the first 3 full pulses from it.
    log["after_silence"] = None
    found = [m for m in (re.match(
        r"^laser: silence close and the first pulse after it \(close_ns, newest URGENT "
        r"issued_ns, pulse_ns, eye sample issued_ns, arrived_ns, pulses between\): "
        r"(\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$", l) for l in laser) if m]
    if len(found) > 1:
        raise LaserReplayError("%d lines of 'silence close and the first pulse after it', "
                               "need at most 1" % len(found))
    if found:
        g = [int(x) for x in found[0].groups()]
        log["after_silence"] = {"close_ns": g[0], "urgent_ns": g[1], "pulse_ns": g[2],
                                "sample_issued_ns": g[3], "sample_arrived_ns": g[4],
                                "between": g[5]}
    found = [m for m in (re.match(r"^laser: after the restart, first 3 shots off by max "
                                  r"([0-9.]+|none) um$", l) for l in laser) if m]
    if len(found) > 1:
        raise LaserReplayError("%d lines of 'after the restart', need at most 1" % len(found))
    log["after_restart_um"] = found[0].group(1) if found else None

    _parse_blink(log, source, sink, laser)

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
            if a < t1 and t0 < b and not (a < t0 and b == cut_end) and \
                    not (a < t0 and cut_end is None and forbidden_after_the_move(log, b - t0)):
                raise LaserReplayError("laser allowed (%d-%d) while the eye moved (%d-%d)"
                                       % (a, b, t0, t1))
    if log["unaccounted"] != 0:
        raise LaserReplayError("unaccounted %d, need 0" % log["unaccounted"])
    if log.get("eye_model"):
        check_aim(log)
    return True


def forbidden_after_the_move(log, after_ns):
    """No pulse ran into the move, and the allowed interval ended after_ns
    after it: the sink logged that it forbade the shutter that long after
    the move (to its 0.1 ms), and that is less than the URGENT deadline."""
    return any("%.1f" % (after_ns / 1e6) == e["forbidden_ms"] and
               after_ns < e["limit_ms"] * 1_000_000 and after_ns < log["limit_ns"]
               for e in log["eye_moved"])


def _parse_eye_model(log, source):
    """The source's eye model: "source: eye samples every …", the drift and
    jump line, and with the shake its head line, every wander turn and
    every microsaccade (the source prints them so the eye can be computed
    again outside it, src/common/eye_model.c, eye_model_shake_lines)."""
    log["eye_sample_ms"] = None
    for line in source:
        m = re.match(r"^source: eye samples every ([0-9.]+) ms while the laser is asked for", line)
        if m:
            log["eye_sample_ms"] = m.group(1)
    models = [m for m in (re.match(
        r"^source: eye model drift_um_s ([0-9.]+) angle_deg (-?[0-9.]+) start_ns (\d+) "
        r"jump_um (-?\d+) (-?\d+) jump_start_ns (-?\d+) jump_ns (\d+) profile (\w+)$", l)
        for l in source) if m]
    if len(models) > 1:
        raise LaserReplayError("%d lines of eye model, need at most 1" % len(models))
    log["eye_model"] = None
    log["shake"] = None
    if models:
        m = models[0]
        if m.group(8) != "cosine":
            raise LaserReplayError("eye model profile %s, the replay knows cosine" % m.group(8))
        log["eye_model"] = {"drift_um_s": float(m.group(1)), "angle_deg": float(m.group(2)),
                            "start_ns": int(m.group(3)),
                            "jump_um": (int(m.group(4)), int(m.group(5))),
                            "jump_start_ns": int(m.group(6)), "jump_ns": int(m.group(7))}
    heads = [m for m in (re.match(
        r"^source: eye model shake seed (\d+) start_ns (\d+) end_ns (-?\d+) tremor_hz ([0-9.]+) "
        r"tremor_um ([0-9.]+) phase_x (-?[0-9.]+) phase_y (-?[0-9.]+) wander_um_s ([0-9.]+) "
        r"turns (\d+) micros (\d+)$", l) for l in source) if m]
    turns = [m for m in (re.match(
        r"^source: eye shake turn (\d+) (\d+) (-?[0-9.]+) (-?[0-9.]+) (-?[0-9.]+) (-?[0-9.]+)$",
        l) for l in source) if m]
    micros = [m for m in (re.match(
        r"^source: eye shake micro (\d+) (\d+) (\d+) (-?[0-9.]+) (-?[0-9.]+)$", l)
        for l in source) if m]
    if not heads:
        if turns or micros:
            raise LaserReplayError("eye shake turns or microsaccades without the shake line")
        return
    if len(heads) != 1:
        raise LaserReplayError("%d eye shake lines, need at most 1" % len(heads))
    if log["eye_model"] is None:
        raise LaserReplayError("an eye shake but no 'source: eye model drift_um_s' line")
    h = heads[0]
    if [int(t.group(1)) for t in turns] != list(range(1, int(h.group(9)) + 1)):
        raise LaserReplayError("the shake line says %s turns, the log lists %d"
                               % (h.group(9), len(turns)))
    if [int(t.group(1)) for t in micros] != list(range(1, int(h.group(10)) + 1)):
        raise LaserReplayError("the shake line says %s microsaccades, the log lists %d"
                               % (h.group(10), len(micros)))
    log["shake"] = {
        "seed": int(h.group(1)), "start_ns": int(h.group(2)), "end_ns": int(h.group(3)),
        "tremor_hz": float(h.group(4)), "tremor_um": float(h.group(5)),
        "phase_x": float(h.group(6)), "phase_y": float(h.group(7)),
        "wander_um_s": float(h.group(8)),
        "turns": [(int(t.group(2)), float(t.group(3)), float(t.group(4)), float(t.group(5)),
                   float(t.group(6))) for t in turns],
        "micros": [(int(u.group(2)), int(u.group(3)), float(u.group(4)), float(u.group(5)))
                   for u in micros]}
    if [t[0] for t in log["shake"]["turns"]] != sorted(t[0] for t in log["shake"]["turns"]):
        raise LaserReplayError("eye shake turns out of time order")


def _parse_blink(log, source, sink, laser):
    """Mode shake-blink: the source's blink ("source: eye model blink"), the
    sink's lines about it (the spot it cut, the hold, the moment it closed
    the gate) and the laser script's two lines about it."""
    found = [m for m in (re.match(r"^source: eye model blink start_ns (\d+) blink_ns (\d+)$", l)
                         for l in source) if m]
    if len(found) > 1:
        raise LaserReplayError("%d lines of 'source: eye model blink', need at most 1"
                               % len(found))
    log["blink"] = ({"start_ns": int(found[0].group(1)), "blink_ns": int(found[0].group(2))}
                    if found else None)
    log["blink_cuts"] = [int(m.group(1)) for m in (re.match(
        r"^sink: laser shutter closed during spot (\d+): eye not visible \(blink\)$", l)
        for l in sink) if m]
    log["blink_holds"] = [int(m.group(1)) for m in (re.match(
        r"^sink: laser held before spot (\d+): eye not visible \(blink\)$", l)
        for l in sink) if m]
    log["not_visible_lines"] = sum(1 for l in sink if "eye not visible (blink)" in l)
    log["blink_closed"] = [int(m.group(1)) for m in (re.match(
        r"^sink: laser blink closed_ns (\d+)$", l) for l in sink) if m]
    found = [m for m in (re.match(
        r"^laser: blink at source start_ns (\d+) for ([0-9.]+) ms; sink \(gate close after the "
        r"start ms, pulses begun while not visible, pulses on at the start, of them not cut, "
        r"allowed ms while not visible, limit ms, close_ns\): ([0-9.]+) (\d+) (\d+) (\d+) "
        r"([0-9.]+) ([0-9.]+) (\d+)$", l) for l in laser) if m]
    if len(found) > 1:
        raise LaserReplayError("%d lines of 'laser: blink at source', need at most 1" % len(found))
    log["blink_check"] = None
    if found:
        g = found[0].groups()
        log["blink_check"] = {"start_ns": int(g[0]), "length_ms": g[1], "delay_ms": g[2],
                              "begun": int(g[3]), "on": int(g[4]), "uncut": int(g[5]),
                              "allowed_ms": g[6], "limit_ms": g[7], "close_ns": int(g[8])}
    found = [m for m in (re.match(r"^laser: after the blink, first 3 shots off by max "
                                  r"([0-9.]+|none) um$", l) for l in laser) if m]
    if len(found) > 1:
        raise LaserReplayError("%d lines of 'after the blink', need at most 1" % len(found))
    log["after_blink_um"] = found[0].group(1) if found else None


def blink_of(log):
    """The blink against the sink's gate and pulses, by the laser script's
    rule (scripts/qnx-laser.sh, mode shake-blink), all on one guest clock:
    the sink closed the gate once, within the URGENT deadline of the
    blink's start; a pulse on at the start was cut at that moment and only
    the spots the sink names as cut by the blink were; no pulse began and
    the laser was not allowed from the close until one eye sample after
    the blink's end; the laser script's own line agrees. Returns
    {"start_ns", "end_ns", "close_ns", "length_ms", "delay_ms", "cut",
    "on", "sample_ns"}."""
    b = log.get("blink")
    if b is None:
        raise LaserReplayError("the source told no blink ('source: eye model blink')")
    if len(log["blink_closed"]) != 1:
        raise LaserReplayError("%d lines of 'sink: laser blink closed_ns', need 1"
                               % len(log["blink_closed"]))
    if log["eye_sample_ms"] is None:
        raise LaserReplayError("a blink but no 'source: eye samples every' line")
    sample = int(round(float(log["eye_sample_ms"]) * 1e6))
    start, end = b["start_ns"], b["start_ns"] + b["blink_ns"]
    close = log["blink_closed"][0]
    if not start <= close <= start + log["limit_ns"]:
        raise LaserReplayError("the gate closed %.1f ms after the blink began (limit %.1f ms)"
                               % ((close - start) / 1e6, log["limit_ns"] / 1e6))
    hold = end + sample
    begun = [n for n, a, _ in log["pulses"] if close <= a < hold]
    if begun:
        raise LaserReplayError("pulses %s began while the eye was not visible" % begun)
    allowed = sum(max(0, min(hi, hold) - max(lo, close)) for lo, hi in log["allowed"])
    if allowed:
        raise LaserReplayError("the laser was allowed %.1f ms while the eye was not visible"
                               % (allowed / 1e6))
    on = [(n, a, e) for n, a, e in log["pulses"] if a < close and e > start]
    past = [n for n, _, e in on if e > close]
    if past:
        raise LaserReplayError("pulses %s ran past the gate close for the blink" % past)
    cut = [n for n, _, e in on if e == close]
    if sorted(log["blink_cuts"]) != cut or any(n not in log["cut"] for n in cut):
        raise LaserReplayError("the sink cut %s for the blink; the pulses cut at its close are %s"
                               % (log["blink_cuts"], cut))
    c = log.get("blink_check")
    if c is None:
        raise LaserReplayError("no 'laser: blink at source' line")
    mine = {"start_ns": start, "length_ms": "%.1f" % (b["blink_ns"] / 1e6),
            "delay_ms": "%.1f" % ((close - start) / 1e6), "begun": 0, "on": len(on),
            "uncut": 0, "allowed_ms": "0.0", "close_ns": close}
    theirs = dict((k, c[k]) for k in mine)
    if theirs != mine:
        raise LaserReplayError("the laser script's blink line says %s, the log's lines give %s"
                               % (theirs, mine))
    return {"start_ns": start, "end_ns": end, "close_ns": close, "length_ms": mine["length_ms"],
            "delay_ms": c["delay_ms"], "cut": cut, "on": [n for n, _, _ in on],
            "sample_ns": sample}


AFTER_BLINK_SHOTS = 3


def after_blink(log, aim):
    """The laser script's rule: the first 3 full pulses that start at or
    after the blink's end, and the largest miss over them, computed again
    from aim (aim_check). Returns (spots, miss); agrees with the line
    "after the blink, first 3 shots off by max X um" to 0.1 um, or raises."""
    if log["after_blink_um"] in (None, "none"):
        raise LaserReplayError("no 'laser: after the blink, first 3 shots off by max' line")
    b = log.get("blink")
    if b is None:
        raise LaserReplayError("the source told no blink ('source: eye model blink')")
    end = b["start_ns"] + b["blink_ns"]
    spots = [n for n, a, _ in log["pulses"] if a >= end and n in aim["pulses"]]
    spots = spots[:AFTER_BLINK_SHOTS]
    if len(spots) != AFTER_BLINK_SHOTS:
        raise LaserReplayError("%d full pulses after the blink, need %d"
                               % (len(spots), AFTER_BLINK_SHOTS))
    miss = max(aim["pulses"][n]["miss"] for n in spots)
    if abs(miss - float(log["after_blink_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("the first 3 shots after the blink miss by %.2f um from the "
                               "model, the log says %s um" % (miss, log["after_blink_um"]))
    return spots, miss


def _saccade(s, d):
    """(done 0..1, rate per second) of a smooth saccade s ns into its d ns:
    (1 - cos(pi s / d)) / 2, as saccade_done() in src/common/eye_model.c."""
    if s <= 0:
        return 0.0, 0.0
    if s >= d:
        return 1.0, 0.0
    return ((1.0 - math.cos(math.pi * s / d)) / 2.0,
            math.pi / (2.0 * d / 1e9) * math.sin(math.pi * s / d))


def eye_state(log, t):
    """The source's model eye at guest time t (ns): (x, y, vx, vy), um and
    um/s, by model_at() and shake_at() of src/common/eye_model.c from the
    log's lines: a constant drift from start_ns, the "eye moved" saccade
    from jump_start_ns, and the shake (tremor that starts at 0, the
    wandering drift turn by turn, every microsaccade begun by then)."""
    m = log["eye_model"]
    if m is None:
        raise LaserReplayError("the source told no eye model")
    if t <= m["start_ns"]:
        return 0.0, 0.0, 0.0, 0.0
    a = m["angle_deg"] * math.pi / 180.0
    s = (t - m["start_ns"]) / 1e9
    x, y = m["drift_um_s"] * s * math.cos(a), m["drift_um_s"] * s * math.sin(a)
    vx, vy = m["drift_um_s"] * math.cos(a), m["drift_um_s"] * math.sin(a)
    if m["jump_start_ns"] >= 0:
        f, r = _saccade(t - m["jump_start_ns"], m["jump_ns"])
        x += f * m["jump_um"][0]
        y += f * m["jump_um"][1]
        vx += r * m["jump_um"][0]
        vy += r * m["jump_um"][1]
    sh = log.get("shake")
    if sh is None or t <= sh["start_ns"] or not sh["turns"]:
        return x, y, vx, vy
    moving = sh["end_ns"] < 0 or t < sh["end_ns"]
    tau = (t if moving else sh["end_ns"]) - sh["start_ns"]
    sec = tau / 1e9
    w = 2.0 * math.pi * sh["tremor_hz"]
    amp = sh["tremor_um"]
    x += amp * (math.sin(w * sec + sh["phase_x"]) - math.sin(sh["phase_x"]))
    y += amp * (math.sin(w * sec + sh["phase_y"]) - math.sin(sh["phase_y"]))
    if moving:
        vx += amp * w * math.cos(w * sec + sh["phase_x"])
        vy += amp * w * math.cos(w * sec + sh["phase_y"])
    k = max(0, bisect.bisect_right([tt[0] for tt in sh["turns"]], tau) - 1)
    t0, tx, ty, tvx, tvy = sh["turns"][k]
    x += tx + tvx * (tau - t0) / 1e9
    y += ty + tvy * (tau - t0) / 1e9
    if moving:
        vx += tvx
        vy += tvy
    for mt, md, mdx, mdy in sh["micros"]:
        if mt >= tau:
            break
        f, r = _saccade(tau - mt, md)
        x += f * mdx
        y += f * mdy
        if moving:
            vx += r * mdx
            vy += r * mdy
    return x, y, vx, vy


def eye_at(log, t):
    """Where the model eye is at guest time t (ns), um: (x, y)."""
    return eye_state(log, t)[:2]


def eye_speed(log, t):
    """The model eye's speed at t, um/s, exact from the same formulas
    (eye_model_speed() in src/common/eye_model.c)."""
    _, _, vx, vy = eye_state(log, t)
    return math.hypot(vx, vy)


def aim_held(log, n, t):
    """The aim of spot n in force at t: the newest update at or before t
    (x, y um), or None before the first."""
    ups = log["aim"].get(n, [])
    k = bisect.bisect_right([u[0] for u in ups], t)
    return ups[k - 1][1:] if k else None


def aim_check(log):
    """The laser script's aim check, computed again (scripts/qnx-laser.sh):
    over every full pulse, every 0.1 ms from its start to its end, the
    aim held then against the model eye. Returns {"err", "untracked",
    "full", "moving", "moving_err", "no_aim", "pulses": {n: {"miss",
    "fast", "moving", "top_um_s"}}}; moving_err is None without a moving
    shot."""
    pulse_ns = log["started"]["pulse_ms"] * 1_000_000
    out = {"err": 0.0, "untracked": 0.0, "full": 0, "moving": 0, "moving_err": None,
           "no_aim": 0, "pulses": {}}
    for n, a, b in log["pulses"]:
        if b - a < pulse_ns:
            continue
        out["full"] += 1
        ups = log["aim"].get(n, [])
        times = [u[0] for u in ups]
        miss, fast, top = 0.0, 0, 0.0
        for t in range(a, b + 1, AIM_STEP_NS):
            x, y, vx, vy = eye_state(log, t)
            v = math.hypot(vx, vy)
            top = max(top, v)
            if v > MOVING_UM_S:
                fast += 1
            out["untracked"] = max(out["untracked"], math.hypot(x, y))
            k = bisect.bisect_right(times, t)
            if k == 0:
                out["no_aim"] += 1
                continue
            miss = max(miss, math.hypot(ups[k - 1][1] - x, ups[k - 1][2] - y))
        moving = fast >= MOVING_SAMPLES
        out["pulses"][n] = {"miss": miss, "fast": fast, "moving": moving, "top_um_s": top}
        out["err"] = max(out["err"], miss)
        if moving:
            out["moving"] += 1
            out["moving_err"] = max(out["moving_err"] or 0.0, miss)
    return out


def check_aim(log):
    """Every pulse has its aim line, every moment of every full pulse an
    aim, no aim update dropped; the miss, the miss without tracking, the
    moving shots and the miss over them computed here agree with the
    laser script's lines (to 0.1 um, the count exactly)."""
    if sorted(log["aim"]) != [n for n, _, _ in log["pulses"]]:
        raise LaserReplayError("aim lines for spots %s, pulses for %s"
                               % (sorted(log["aim"]), [n for n, _, _ in log["pulses"]]))
    if log["aim_kept"] != (0, 0):
        raise LaserReplayError("aim updates not kept or lost: %s" % (log["aim_kept"],))
    if log["aim_error"] is None:
        raise LaserReplayError("an eye model but no 'laser: aim error' lines")
    c = aim_check(log)
    if c["full"] != log["done"]["full"]:
        raise LaserReplayError("%d full pulses, laser done says %d" % (c["full"], log["done"]["full"]))
    if c["no_aim"]:
        raise LaserReplayError("%d moments of full pulses without an aim" % c["no_aim"])
    logged = log["aim_error"]
    if abs(c["err"] - float(logged["max_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("aim error from the model %.2f um, the log says %s um"
                               % (c["err"], logged["max_um"]))
    if abs(c["untracked"] - float(logged["untracked_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("aim error without tracking from the model %.2f um, the log "
                               "says %s um" % (c["untracked"], logged["untracked_um"]))
    if c["moving"] != logged["moving_shots"]:
        raise LaserReplayError("moving shots from the model %d, the log says %d"
                               % (c["moving"], logged["moving_shots"]))
    if (c["moving_err"] is None) != (logged["moving_um"] == "none") or (
            c["moving_err"] is not None and
            abs(c["moving_err"] - float(logged["moving_um"])) > AIM_TOLERANCE_UM):
        raise LaserReplayError("aim error over the moving shots from the model %s um, the log "
                               "says %s um" % (c["moving_err"], logged["moving_um"]))
    return c


def mean_speed(log, t, period_ns):
    """The eye's mean speed over the period_ns before t, um/s: what a
    tracker sees from two samples that far apart."""
    x0, y0 = eye_at(log, t - period_ns)
    x1, y1 = eye_at(log, t)
    return math.hypot(x1 - x0, y1 - y0) / (period_ns / 1e9)


def fast_closes(log, either_way=False):
    """When each "eye moving fast" close happened. The sink's line has no
    time: it gives the expected miss M and the speed V the sink measured
    from its two newest eye samples. So each close is placed on the model
    eye: the newest sample is where the model's mean speed over one sample
    period first rises through V after the previous close; the close is
    that plus the sample's age, M / V less one period (the sink's rule:
    miss = speed x (age + one period)). It lasts while the model's mean
    speed times (age + period) stays over the limit. Each must fall before
    the spot its line names. either_way: the newest sample is where the
    mean speed first passes V, up or down (scene shake-blink: the sink
    closed a second time while the large saccade slowed down). Returns
    [{"spot", "miss_um", "um_s", "limit_um", "close_ns", "open_ns"}] in
    guest ns."""
    if not log["fast_holds"]:
        return []
    if log["eye_sample_ms"] is None:
        raise LaserReplayError("fast closes but no 'source: eye samples every' line")
    period = int(round(float(log["eye_sample_ms"]) * 1e6))
    t = log["laser_start_ns"]
    end = log["laser_done_ns"]
    starts = [a for _, a, _ in log["pulses"]]
    out = []
    for h in log["fast_holds"]:
        v = float(h["um_s"])
        react_ns = float(h["miss_um"]) / v * 1e9
        age = max(0, int(round(react_ns)) - period)
        prev = mean_speed(log, t, period)
        found = None
        s = t + AIM_STEP_NS
        while s <= end:
            cur = mean_speed(log, s, period)
            if prev < v <= cur or (either_way and prev >= v > cur):
                found = s
                break
            prev, s = cur, s + AIM_STEP_NS
        if found is None:
            raise LaserReplayError("eye moving fast at %d um/s: the model eye never reaches it "
                                   "after %d" % (h["um_s"], t))
        close = found + age
        s = close
        while s <= end and mean_speed(log, s, period) * react_ns / 1e9 > h["limit_um"]:
            s += AIM_STEP_NS
        before = sum(1 for a in starts if a <= close) + 1
        if before != h["spot"]:
            raise LaserReplayError("the close at %.1f um/s placed before spot %02d, its line says "
                                   "%02d" % (v, before, h["spot"]))
        out.append({"spot": h["spot"], "miss_um": h["miss_um"], "um_s": h["um_s"],
                    "limit_um": h["limit_um"], "close_ns": close, "open_ns": s})
        t = s
    return out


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


AFTER_RESTART_SHOTS = 3


def after_restart(log, aim):
    """The laser script's rule (scripts/qnx-laser.sh): the first 3 full
    pulses from the first pulse after the silence close, and the largest
    miss over them, computed again from aim (aim_check). Returns (spots,
    miss); agrees with the line "after the restart, first 3 shots off by
    max X um" to 0.1 um, or raises."""
    if log["after_restart_um"] in (None, "none"):
        raise LaserReplayError("no 'laser: after the restart, first 3 shots off by max' line")
    s = log["after_silence"]
    if s is None:
        raise LaserReplayError("no 'laser: silence close and the first pulse after it' line")
    spots = [n for n, a, _ in log["pulses"] if a >= s["pulse_ns"] and n in aim["pulses"]]
    spots = spots[:AFTER_RESTART_SHOTS]
    if len(spots) != AFTER_RESTART_SHOTS:
        raise LaserReplayError("%d full pulses after the restart, need %d"
                               % (len(spots), AFTER_RESTART_SHOTS))
    miss = max(aim["pulses"][n]["miss"] for n in spots)
    if abs(miss - float(log["after_restart_um"])) > AIM_TOLERANCE_UM:
        raise LaserReplayError("the first 3 shots after the restart miss by %.2f um from the "
                               "model, the log says %s um" % (miss, log["after_restart_um"]))
    return spots, miss


def held_in_gaps(log):
    """Mode shake-kill: when each "eye moving fast" close happened, from the
    sink's allowed intervals, not from the model eye. A hold before spot N
    is the gap between two allowed intervals that ends where pulse N
    starts; the gap that begins at the silence close holds the hold made
    while the shutter was already closed (its line has no time). Returns
    [{"spot", "miss_um", "um_s", "limit_um", "close_ns", "open_ns",
    "in_silence"}] in guest ns."""
    starts = dict((n, a) for n, a, _ in log["pulses"])
    allowed = log["allowed"]
    gaps = [(allowed[i][1], allowed[i + 1][0]) for i in range(len(allowed) - 1)]
    silence = silence_close(log)["close_ns"]
    out = []
    for h in log["fast_holds"]:
        if h["cut"]:
            raise LaserReplayError("an eye-fast close cut spot %02d; scene shake-kill draws holds "
                                   "between pulses only" % h["spot"])
        at = [g for g in gaps if g[1] == starts[h["spot"]]]
        if len(at) != 1:
            raise LaserReplayError("the hold before spot %02d: no gap in the allowed intervals "
                                   "ends where its pulse starts" % h["spot"])
        close, open_ = at[0]
        out.append({"spot": h["spot"], "miss_um": h["miss_um"], "um_s": h["um_s"],
                    "limit_um": h["limit_um"], "close_ns": close, "open_ns": open_,
                    "in_silence": close == silence})
    return out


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
