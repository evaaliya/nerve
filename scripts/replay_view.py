"""Opens the replay recording in a Rerun window at the right moment and can save a screenshot of it.

    build/replay/venv/bin/python scripts/replay_view.py --rrd build/replay/ours-flood-11.rrd
        opens the window on the close-up tab and plays the take in a loop
        from its start; Space pauses;
    ... --shot evidence/replay-ours-stop.png
        opens the window at the last frame (our arm at rest), saves a
        screenshot, closes the window;
    ... --shot FILE --at-video-s 0
        the same at a screen time of the take (0: the first shot);
    ... --rrd build/replay/laser-kill-move.rrd --at-video-s=-1.5 --paused
        opens the window paused at that screen time; Space plays.
        Any recording with a "video" timeline and a .rbl next to it
        (the laser replay too) opens this way.
    ... --rrd build/replay/laser-shake.rrd --panel retina (or spots)
        opens scene C with the retina alone, or the spots view with the
        signal path under it, filling the space between the caption and
        the clock (laser-shake-retina.rbl next to the .rrd),
        for a full-screen take of it; the default "both" opens both.

The window opens on the "close-up" tab; the UI zoom is set to
100 % + UI_ZOOM_STEPS x 10 % so the text is readable on a 1080p video.

The blueprint (layout, camera, playback 0.02) is inside the .rrd; the
time cursor is not part of a blueprint, so it is set here through the
viewer's gRPC port. The viewer listens on 127.0.0.1 only.
"""

import argparse
import signal
import socket
import subprocess
import sys
import time

import numpy as np
from rerun.experimental import ViewerClient

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay_rrd  # noqa: E402
import laser_replay_rrd  # noqa: E402

PORT = 9876
# The whole interface (captions, clock, labels) larger for a 1080p
# video: the viewer's own UI zoom, from 100 % in steps of 10 %.
UI_ZOOM_STEPS = 3


def port_taken():
    """A viewer already on the port would take the recording and the new
    one would exit: the window and the screenshot would be the old one's."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def stop(proc):
    """The viewer app runs as a child of the launcher: stop the whole group."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    proc.wait(timeout=10)


def connect(proc, limit_s=30.0):
    url = "rerun+http://127.0.0.1:%d/proxy" % PORT
    t0 = time.monotonic()
    while True:
        if proc.poll() is not None:
            sys.exit("replay_view: the viewer exited with %d" % proc.returncode)
        try:
            client = ViewerClient.connect(url)
            client.get_state()
            return client
        except Exception as e:  # the viewer is still starting
            if time.monotonic() - t0 > limit_s:
                stop(proc)
                sys.exit("replay_view: no viewer at %s after %.0f s: %s" % (url, limit_s, e))
            time.sleep(0.5)


def blueprint_file(rrd, panel):
    """The layout the window opens with: the .rbl next to the recording,
    or for one panel of scene C its own (laser_replay_rrd.panel_rbl)."""
    if panel == "both":
        return os.path.splitext(rrd)[0] + ".rbl"
    return laser_replay_rrd.panel_rbl(rrd, panel)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rrd", required=True)
    ap.add_argument("--rerun", default=os.path.join(os.path.dirname(sys.executable), "rerun"))
    ap.add_argument("--shot", help="save a screenshot at the last frame and close")
    ap.add_argument("--at-ms", type=float, default=None,
                    help="cursor, ms after person in (real time; shown at its screen time)")
    ap.add_argument("--at-video-s", type=float, default=None,
                    help="cursor, seconds of screen time from the start of the take")
    ap.add_argument("--paused", action="store_true",
                    help="open paused at the cursor (Space plays)")
    ap.add_argument("--panel", choices=("both",) + laser_replay_rrd.ONE_PANEL, default="both",
                    help="scene C: open the retina or the spots view and signal path alone (default both)")
    a = ap.parse_args(argv)

    rbl = blueprint_file(a.rrd, a.panel)
    if not os.path.exists(rbl):
        if a.panel != "both":
            sys.exit("replay_view: no %s; only scene C has one-panel layouts: run make "
                     "laser-replay-c-rrd" % rbl)
        sys.exit("replay_view: no %s; run make replay-rrd, make laser-replay-a-rrd or make laser-replay-b-rrd" % rbl)
    if port_taken():
        sys.exit("replay_view: a viewer already listens on 127.0.0.1:%d; close that window "
                 "first (it would show its own recordings, not this one)" % PORT)
    args = [a.rerun, "--bind", "127.0.0.1", "--port", str(PORT), a.rrd, rbl]
    if a.shot:
        args += ["--window-size", "1920x1080"]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    client = connect(proc)
    # The recording loads asynchronously; give it a moment before seeking.
    time.sleep(2.0)
    # The zoom is a viewer setting that outlives the window: start from
    # 100 % every time, so every run looks the same.
    client.run_command("ui.reset_ui_zoom")
    for _ in range(UI_ZOOM_STEPS):
        client.run_command("ui.zoom_in_ui")
    # The cursor is on the "video" timeline (screen time); a real
    # time is put at its own screen time (replay_rrd.video_ns).
    if a.at_video_s is not None:
        video_ns = int(round(a.at_video_s * 1e9))
    elif a.at_ms is not None:
        video_ns = replay_rrd.video_ns(int(round(a.at_ms * 1e6)))
    elif a.shot:
        video_ns = replay_rrd.video_ns(replay_rrd.LAST_FRAME_NS)
    else:
        video_ns = 0
    state = "paused" if a.shot or a.paused else "playing"
    client.set_time(replay_rrd.VIDEO_TIMELINE, duration=np.timedelta64(video_ns, "ns"),
                    play_state=state)
    print("replay_view: viewer pid %d, take at %.3f s, %s" % (proc.pid, video_ns / 1e9, state))
    if a.shot:
        time.sleep(2.0)
        os.makedirs(os.path.dirname(os.path.abspath(a.shot)), exist_ok=True)
        client.save_screenshot(a.shot)
        print("replay_view: screenshot %s" % a.shot)
        stop(proc)
    elif a.paused:
        print("replay_view: paused at %.3f s of screen time; Space plays and pauses"
              % (video_ns / 1e9))
    else:
        print("replay_view: playing the take in a loop (%.1f s); Space pauses and resumes. "
              "Approach x%d slower, from %+.0f ms slow motion x%d (playback %.2fx)"
              % (replay_rrd.video_end_ns() / 1e9, replay_rrd.APPROACH_SLOWDOWN,
                 replay_rrd.SLOW_FROM_NS / 1e6, replay_rrd.EVENT_SLOWDOWN,
                 replay_rrd.PLAYBACK_SPEED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
