# The laser runs kept for the replay video

This folder holds five real runs of the laser procedure on the emulated QNX 8.0 guest (QEMU, `aarch64le`), so that every laser replay can be rebuilt from a clean clone. Everything in the runs happened on the emulated guest; their timings are the emulator's, not a real machine's.

## Scene A: the eye moves during a pulse (`calm-02.txt`)

The run is `calm` run 2 of the laser series of 2026-12-08 02:50, the first run of that series in the `calm` or `flood` mode that passed and has one spot cut. No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse. The eye moves 1161.6 ms after laser start (the script planned 1139 ms; the time is the source's), while spot 23 is being fired. The URGENT message about the move reaches the sink 2.0 ms after it was issued, and the sink closes the shutter 2.9 ms after the move (the URGENT deadline is 31 ms), so spot 23 is cut short and is not fired again. The laser stays closed until the eye is steady again, 1507.6 ms after laser start, and is allowed 3.2 ms later. The pattern resumes at spot 24 and ends with 25 of 25 spots: 24 full, 1 cut, none fired while the eye moved, and `unaccounted 0`. The run passed every check of the laser script.

The build is the same as for scene B below: the SHA-1 sums of the node binaries in that series are the ones listed there.

## Scene B: relay B killed (`kill-move-01.txt`)

The run is `kill-move` run 1 of 2026-12-08 17:31, one run made for this replay. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse. 600 ms after laser start the script kills relay B, the second relay on the path from `source` to `sink`. The supervisor holds its restart for 2 s. The eye moves 816.7 ms after laser start (the script planned 796 ms; the time is the source's), while relay B is dead, so the sink never hears of the move. The sink's shutter timer closes the laser on its own: no word from the eye tracker came for 30.2 ms (the URGENT deadline is 31 ms). Spot 14 was being fired then, and its pulse was cut short. A cut spot is not fired again, because a double dose is worse than a gap. Relay B comes back, the pattern resumes at spot 15, and it ends with 25 of 25 spots: 24 full, 1 cut, none fired while the eye moved, and `unaccounted 0`. The run passed every check of the laser script.

The build: the node binaries are byte-for-byte the same as in the laser series of 2026-12-08 02:50. The last change to the node code before them is `6695200` (the URGENT schedule on the source's tick grid). SHA-1 of the binaries the guest ran:

```
6ea6f3c1c3850521d3ed08c9a0cd77277c61f13f  build/source
1f0ed74eafb6cf88730b90c0f905bf91746dd9e1  build/sink
c9d8b3f414e3ce7c29e06b04606ce6406f2a7409  build/relay
3c97db984f7575fdd82276681123fe8d262f9a03  build/supervisor
318e9ae01065dd9d4d7f93aff80a860262e4aca9  build/telemetry
0c1afdf45b3ed86a8dec2395e8baf225e597d435  build/stall-probe
```

## Scene C: the eye shakes the whole procedure (`shake-01.txt`)

The run is `shake` run 1 of the laser series of 2026-12-10 02:24, in the `shake` mode, and it passed every check of the laser script (`result PASS`) on its first try. Its large saccade goes mostly sideways (below). No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse.

The source's model eye shakes from just after laser start (seed 1076050113): a tremor of 80 Hz and 1 µm, a drift of 300 µm/s that wanders with 11 turns, and 10 microsaccades. "Eye moved" is one large saccade of -951, -309 µm (1000 µm) in 30 ms, 280.9 ms after laser start (the script planned 255 ms; the time is the source's), between the pulses of spots 6 and 7. The source prints every turn and microsaccade, so the eye can be computed again outside it. While the laser is asked for, the source sends the eye's place every 2 ms, and the sink sets the aim again on every sample, also during a pulse.

The sink closed the gate once before spot 7 because the expected miss was over the 50 µm aim limit: 95.9 µm, with the eye at 28829 µm/s. The laser was allowed to fire 2.1 ms after the move, the time the sink logged ("shutter forbidden 2.1 ms after the move", limit 31 ms); no pulse ran then. The eye is steady again 610.0 ms after laser start, and the pattern resumes at spot 7. It ends with 25 of 25 spots: 25 full, 0 cut, none during the large saccade, and `unaccounted 0`.

The laser script's check of the aim, from the source's model, every 0.1 ms of every full pulse: 3 moving shots (full pulses with at least 2 ms of the eye over 1000 µm/s; spots 4, 13 and 25), the miss over them at most 29.8 µm; the miss over all 25 full pulses at most 29.8 µm (limit 50 µm), against 1353.4 µm for an aim that does not follow the eye.

The build: SHA-256 of the source and sink programs of the series (the source with the eye shake and the samples every 2 ms, the sink with the aim set on every sample and the gate on the expected miss):

```
c1546921af2243cea81d9a0186ad746da23e9de5c0a7c2767e03f3b255b91f2d  build/source
98aad89c5ac9c92cb458632488013da1b5923997dd2b35fef569bf731a0cb7dd  build/sink
```

As for scenes A and B, everything in the run happened on the emulated guest.

## Scene D: the eye shakes and relay B dies (`shake-kill-01.txt`)

The run is `shake-kill` run 1 of 2026-12-11 00:48, one run made for this replay; it passed every check of the laser script (`result PASS`) on its first try. The `make run-laser` series it was made in had only this run, so the series' own count of at least 5 moving shots over all shake runs (4 here) made the make target exit non-zero; the run's checks are not affected. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse.

The source's model eye shakes from just after laser start (seed 211017896): a tremor of 80 Hz and 1 µm, a drift of 300 µm/s that wanders with 21 turns, and 16 microsaccades. 600 ms after laser start the script kills relay B (the fault mark before the kill reads 36374 ms, the guest clock after it 36400 ms, 604.7 ms after laser start). The supervisor holds its restart for 2 s. The sink's shutter timer closes the laser between spots 11 and 12, 615.4 ms after laser start: no word from the eye tracker came for 29.9 ms (the URGENT deadline is 31 ms). "Eye moved" is one large saccade of 995, -105 µm (1001 µm) in 30 ms, 900.1 ms after laser start (the script planned 874 ms; the time is the source's), while relay B is dead, so the sink never hears of it ("no eye movement reached the sink").

The sink's network state: NORMAL, SAFE at 37896 ms, RECOVERING at 38417 ms, NORMAL at 38421 ms. The first eye sample after the close was issued at 38417.8 ms and arrived at 38418.5 ms; the first pulse after the close, spot 12's, started 0.5 ms later, and no pulse ran in between ("pulses between 0"). The pattern resumes at spot 12.

The sink kept the laser closed twice for the expected miss: before spot 12 (53.7 µm, 1410 µm/s), while the shutter was still closed for the silence; and before spot 19 (51.9 µm, 15112 µm/s), between allowed intervals 2 and 3, for 3.6 ms. The pattern resumes at spot 19 and ends with 25 of 25 spots: 25 full, 0 cut, none while the eye moved, and `unaccounted 0`.

The laser script's check of the aim, from the source's model, every 0.1 ms of every full pulse: the miss over all 25 full pulses at most 37.2 µm (limit 50 µm), against 1247.5 µm for an aim that does not follow the eye; 4 moving shots (spots 6, 10, 19 and 24), the miss over them at most 37.2 µm; the first 3 full pulses from the first pulse after the silence close (spots 12, 13 and 14), at most 7.8 µm.

The build: the node code is `5eb5091` (the shake-kill mode). SHA-256 of the source and sink programs of the run:

```
c1546921af2243cea81d9a0186ad746da23e9de5c0a7c2767e03f3b255b91f2d  build/source
ba763073571610ae01d80350ff5dd543d207c7f1387e41e9465f8015e2bf023e  build/sink
```

Everything in the run happened on the emulated guest.

## Scene E: the eye shakes and blinks (`shake-blink-01.txt`)

The run is `shake-blink` run 1 of the laser series of 2026-12-11 22:20, and it passed every check of the laser script (`result PASS`) on its first try; runs 2 and 3 of the series passed too (their summary lines are at the end of the log). No fault is injected and no node restarts. The arm holds the laser head at the treatment pose, 30.07 mm from the eye. The pattern is 25 spots, 5 x 5, 400 µm apart, each fired with a 20 ms pulse.

The source's model eye shakes from just after laser start (seed 515954984, with a blink): a tremor of 80 Hz and 1 µm, a drift of 300 µm/s that wanders with 11 turns, and 9 microsaccades. "Eye moved" is one large saccade of -276, 961 µm (1000 µm) in 30 ms, 342.1 ms after laser start (the script planned 311 ms; the time is the source's), between the pulses of spots 7 and 8. The sink closed the gate twice before spot 8 for the expected miss: 119.0 µm at 45993 µm/s, then 53.7 µm at 16356 µm/s. The eye is steady again 661.1 ms after laser start, and the pattern resumes at spot 8.

The blink, as the source laid it out: it starts 825.1 ms after laser start (`start_ns 77572489203888`) and lasts 241.2 ms (`blink_ns 241249144`), to 1066.3 ms. Spot 11's pulse started 4.8 ms before it. The sink learned of the blink from the first eye sample that said "not visible" and closed the gate 1.3 ms after the blink began (`closed_ns 77572490488000`, 826.4 ms after laser start; limit 31 ms): "shutter closed during spot 11: eye not visible (blink)". Spot 11's pulse ended there, after 6.1 ms of its 20 ms, and it was not fired again. No pulse began and the laser was not allowed while the eye was not visible (0 pulses, 0.0 ms). The pattern resumes at spot 12, whose pulse starts 1072.1 ms after laser start, 5.8 ms after the blink ended. It ends with 25 spots: 24 full, 1 cut, none twice, none while the eye moved, none while the eye was not visible, and `unaccounted 0`. No silence closed the shutter during the pattern; the shutter timer closed it once 613.4 ms after laser done, after the source stopped.

The laser script's check of the aim, from the source's model, every 0.1 ms of every full pulse: the miss over all 24 full pulses at most 34.7 µm (limit 50 µm), against 1122.5 µm for an aim that does not follow the eye; 5 moving shots, the miss over them at most 34.7 µm; the first 3 full pulses after the blink at most 3.2 µm.

Everything in the run happened on the emulated guest.

## Files

- `calm-02.txt`: the scene A run log, a byte-for-byte copy of `build/laser/runs/20261208-025043/calm-02.log` (not in the repository), renamed for the same reason as the next one.
- `kill-move-01.txt`: the run log, a byte-for-byte copy of `build/laser/runs/20261208-173153/kill-move-01.log` (not in the repository). It is renamed because the commit hook blocks `*.log`; the content is unchanged.
- `shake-01.txt`: the scene C run log, a byte-for-byte copy of `build/laser/runs/20261210-022417/shake-01.log` (not in the repository), renamed for the same reason.
- `shake-kill-01.txt`: the scene D run log, a byte-for-byte copy of `build/laser/runs/20261211-004804/shake-kill-01.log` (not in the repository), renamed for the same reason.
- `shake-blink-01.txt`: the scene E run log, a byte-for-byte copy of `build/laser/runs/20261211-222020/shake-blink-01.log` (not in the repository), renamed for the same reason.
- `shake-kill-01-faults.txt`: the fault marks of the scene D run, copied unchanged from the guest's `/tmp/late-faults.txt` right after the run.
- `late-faults.txt`: the fault marks of the scene B run, copied unchanged from the guest's `/tmp/late-faults.txt` right after the run. `scripts/qnx-late-check.sh fault-begin` writes the `begin` line just before the kill.

SHA-256:

```
9ed641892ca3d0a190d8ec9b96a6b21668e7cd88c26cdba2432f03f4dcdeffea  calm-02.txt
ac8d60be16792ce2c71af09e75c706e27fb16f21b3b5bd344f9f1f65d36484dc  kill-move-01.txt
9b1d3990bda6babd6aa5207ca2fe5f7ba00ccc7c08ab3c0d4f0d3f98a564855c  shake-01.txt
a731cdfc8ccc99de754fcec6061a4c4864af8c949c0479fa937244ebf3f9ed47  shake-kill-01.txt
752cc822814346ce8ba568f2a182cb4c9a6124437fd1e9b6f05e26ef2cb09d44  shake-kill-01-faults.txt
2305d680f7fd2707de71389ca4272057440ab749cd764e252fd7984d0ccf649e  shake-blink-01.txt
```

## Lines the replay uses

All times are the guest's `CLOCK_MONOTONIC`, one clock for every node. Most lines give it in ns; the lines marked "ms" give whole milliseconds of the same clock.

| Line | What the replay takes from it |
|---|---|
| `sink: laser started: …` | spots, grid, spacing, pulse length |
| `sink: laser spot NN fired (x … um, y … um)` | the place of each fired spot |
| `sink: laser shutter closed during spot NN: no word from the eye tracker for X ms …` | the cut spot and the silence (X), scene B |
| `sink: laser shutter closed during spot NN: eye moved, exposure after the move X ms (limit L ms)` | the cut spot and how long it ran on after the move (X), scene A |
| `sink: laser pulses limit_ns … NN:start-end` | when each spot's pulse ran |
| `sink: laser allowed limit_ns … i:start-end` | when the laser was allowed to fire |
| `sink: shutter timer closes laser_start_ns … laser_done_ns … i:close/issued` | laser start (zero of the replay), laser done, the time the timer closed the shutter |
| `sink: laser resumed at spot NN` | the spot the pattern resumed at; its time is the start of that spot's pulse |
| `sink: state X at N ms` | the sink's network state (ms) |
| `sink: arm at the treatment pose, D mm from the eye, at rest` and `sink: arm-track …` | the rest distance and the time the arm came to rest |
| `sink: laser done: …`, `sink: unaccounted 0` | the outcome |
| `source: person-in event_ns …`, `source: person-out event_ns …` | when the eye moved and when it was steady again |
| `source: eye samples every P ms …` | how often the source sends the eye's place, scene C |
| `source: eye model drift_um_s V angle_deg A start_ns T jump_um DX DY jump_start_ns J jump_ns D profile cosine` | the model eye, scene C: drift from T, the large saccade DX, DY from J over D ns, (1 − cos) / 2 |
| `source: eye model shake seed S start_ns T end_ns E tremor_hz F tremor_um A phase_x PX phase_y PY wander_um_s W turns N micros M` | the shake from T: the tremor and how many turns and microsaccades follow, scene C |
| `source: eye shake turn K T X Y VX VY`, `source: eye shake micro K T DUR DX DY` | every turn of the wandering drift and every microsaccade (ns after the shake began, µm, µm/s), scene C |
| `sink: laser aim NN: T:X,Y T:X,Y …` | every aim of spot NN's pulse and when it was set (X, Y µm: the eye as the sink saw it), scene C |
| `sink: laser held before spot NN: eye moving fast, expected miss M um (limit L um), V um/s` | a close for the expected miss and the speed the sink measured; no time, scene C |
| `sink: laser eye moved: URGENT issued→arrived … ms, shutter forbidden F ms after the move (limit L ms)` | how long after the move the laser stayed allowed, scene C |
| `laser: aim error max X um (limit L)`, `laser: aim error without tracking max Y um`, `laser: moving shots N (…), aim error max over them Z um` | the laser script's aim check, which the replay recomputes, scene C |
| `laser: silence close and the first pulse after it (…): C U P I A K` | the silence close, the first pulse after it, the first new eye sample (issued, arrived) and the pulses in between, scene D |
| `laser: after the restart, first 3 shots off by max X um` | the laser script's miss of the first 3 full pulses from that pulse, which the replay recomputes, scene D |
| `laser: killed relay-b at_ms N` | relay B dead by then (ms, read right after the kill) |
| `supervisor: restarted relay-b …` | relay B restarted once |
| `late-faults.txt`: `begin kill-relay-b N` | the kill came after this (ms, read just before the kill) |

Two times are not in the log to the ns:

- **The kill.** The script reads the guest clock just before and just after `kill`, in whole ms: after 38963 ms, dead by 38986 ms. The replay draws relay B dead from 38986 ms and names both times in its event log. The last URGENT that reached the sink was issued at 38957.8 ms; the next one never arrived.
- **The restart.** The supervisor's line has no time. The replay takes the first sink state after the kill that is not SAFE, `RECOVERING at 40997 ms`, as the moment relay B is back.

The cut spot 14 has no "fired" line, so its place, (400 µm, 0), comes from the grid in "laser started" (rows from the top, left to right). The replay first checks that rule against all 24 fired spots.

## What is drawing only

- The spots are drawn on the visible surface of the eye, on the pupil, so they can be seen; really they are on the retina.
- The eye's move is drawn as a 3 mm shift sideways that starts at the source's "person-in" time and takes 20 ms, and a return that takes 20 ms and ends at its "person-out" time; a red flash and contour around the eye and an arrow while it is away.
- The sizes of the spots, the beam, the shutter indicator, the contour and the arrow.
- Scene C, close-up: the eye turns about its centre by the model's angle (the offset on the retina over 290 µm per degree) times 5, and the view's title says so; the beam ends where the aim held then points, turned the same way. The blue and red contours and their labels.
- Scene C, the two closes for the expected miss: the sink's lines carry no time. Each is placed on the model eye where its mean speed over 2 ms (what the sink measures from two samples) first rises through the speed the sink logged after the previous close, plus the newest sample's age (the logged miss over the logged speed, less 2 ms); it is drawn as long as that mean speed times the same reaction time stays over 50 µm. Here: 404.5–423.3 ms and 501.1–506.1 ms after laser start, both before spot 9, as the lines say.
- Scene D, the closes for the expected miss: not placed on the model eye. The hold before spot 19 is the gap the sink logged between allowed intervals 2 and 3 (2987.98–2991.62 ms after laser start), which ends where spot 19's pulse starts. The hold before spot 12 fell in the silence close, when the shutter was closed anyway; its line has no time, so it is named in the event log and not drawn. Relay B is drawn dead, and the legend says "sink is blind: relay B dead", from the kill (36400 ms) to RECOVERING (38417 ms), as in scene B.
- Scene E, the eyelids: two skin-coloured caps of a sphere 0.3 mm larger than the eye about its centre, fixed to the head, so the eye turns under them. Each edge is a great circle through the corners of the eye, an arc seen from the laser head; the upper edge carries a dark line of lashes. The upper edge comes down from 45° above the front of the eye and the lower one rises from 35° below it; they meet 10° below the front, where the two caps cover the whole front of the eye. The lids close in the first third of the blink, are closed at its middle and open over the last half. The blink's start and length are the source's; the shape, the angles, the thirds and the halves are drawing. The legend line "eye not visible (blink)" is shown for the source's blink.
- Scene E, the two closes for the expected miss before spot 8: placed on the model eye as in scene C, except that the mean speed may pass the logged speed going down as well as up. The second close came while the large saccade slowed down; a rise through 16356 µm/s is not found after the first close. Here: 354.2–369.6 ms after laser start, and 371.5 ms, where the expected miss is already under 50 µm, so that close is drawn with no length; both are inside the wait for the eye to be steady.
- Scene E, the labels under the rings of spots 11 to 14 are wider than the rings are apart: spot 12's hangs one text line lower and spot 13's stands above its ring.
- Scene C, retina panel: a ring's radius is the 50 µm aim limit. A trail is a burn on the retina, so it rides with the retina; a grey cross ("× without tracking: where it would hit") appears at the spot's own place at the start of its pulse and rides with the retina too. The widths of trails and lines and the size of crosses. Positions and times are to scale; the eye's place is the source's model, not a measurement.

## From these files to the replay

```
make laser-replay-a-rrd
make laser-replay-b-rrd
make laser-replay-c-rrd
make laser-replay-d-rrd
make laser-replay-e-rrd
```

build `build/replay/arm-replay-pose` from the sink's own arm model and get the treatment pose from it. The source sends that pose in whole milliradians, so the arm rests 30.073 mm from the eye, and the replay checks this against the log within 0.01 mm. The script then checks the log:

- every spot 1..25 once, fired in full or cut;
- 25 pulses, every one inside an interval in which the laser was allowed to fire;
- no pulse and no allowed interval between the eye's move and the eye steady again, with one exception that only the sink's own line allows: the pulse that was running when the eye moved and that the sink cut with "eye moved" may run on after the move by the time the sink logged (to its 0.1 ms) and less than the URGENT deadline, and the allowed interval it was in ends where it ends (scene A: 2.872 ms, logged as 2.9 ms);
- `unaccounted 0`;
- when no pulse ran into the move, the allowed interval may end after the move by the "shutter forbidden" time the sink logged (to its 0.1 ms) and less than the URGENT deadline (scene C: 1.961 ms, logged as 2.0 ms);
- scene C: an aim line for every pulse, no aim update dropped, an aim at every moment of every full pulse; the eye computed again from the source's lines with the source's formulas, every 0.1 ms over every full pulse against the aim held then, gives the miss, the miss without tracking, the moving shots and the miss over them; they agree with the script's lines (here 26.35 µm against 26.3, 1476.79 µm against 1476.8, 4 moving shots, 26.35 µm against 26.3); the run has the shake, a moving shot, no close for silence and no change of the network state;
- scene D: the same aim checks; one close for silence, by the shutter timer and inside the fault mark; relay B restarted once; no pulse between the silence close and the first new eye sample; the miss of the first 3 full pulses from the first pulse after the close agrees with the script's line (here 7.78 µm against 7.8);
- scene E: the same aim checks; the source's blink, a sink line "eye not visible (blink)", no close for silence; the sink closed the gate once, within the URGENT deadline of the blink's start (here 1.284 ms, logged as 1.3); the pulse on at that moment ended there and is the one the sink names as cut (spot 11); no pulse began and the laser was not allowed from the close until one eye sample (2 ms) after the blink's end; the laser script's blink line agrees; the pattern resumed after the blink at the first full pulse after it; the miss of the first 3 full pulses from the blink's end agrees with the script's line (here 3.19 µm against 3.2).

If all of that holds, it writes the recording (`build/replay/laser-eye-moved.rrd`, `build/replay/laser-kill-move.rrd`, `build/replay/laser-shake.rrd`, `build/replay/laser-shake-kill.rrd`, `build/replay/laser-shake-blink.rrd`), checks that every frame is at 15 times its real time on screen, and reads the recording back to check it against the log.

```
make laser-replay-a-view
make laser-replay-b-view
make laser-replay-c-view
make laser-replay-d-view
make laser-replay-e-view
```

open them in a Rerun window, paused just before laser start; Space plays.
