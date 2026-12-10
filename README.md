# NERVE: a retinal laser that keeps its aim on a shaking eye, on QNX 8.0

A laser fires 25 spots onto the retina while the eye never stays still: it trembles, drifts and twitches several times a second. NERVE is the real-time network that carries the eye's position to the laser and decides, every few milliseconds, whether the laser may fire. The eye's position reaches the laser every 2 ms, the aim follows it, and the shutter closes as soon as the eye moves faster than the network can follow. It closes within the 31 ms deadline even when a node on the signal path is killed.

What the runs on QNX 8.0 show (emulated guest in QEMU):

- **Firing on a moving eye.** 25 shots were fired while the eye was in mid-twitch, every one within 50 µm of its spot (the worst 45.4 µm). Without tracking, the same pattern would have missed by up to 1.5 mm.
- **A dead node does not blind the laser to danger.** A relay on the path is killed during the procedure and the eye moves while it is dead. The sink notices the silence and a kernel timer closes the shutter; no spot is fired on a moved eye.
- **No signal disappears silently.** Every signal ends as on time, late, lost or dropped, and the books balance (`unaccounted 0`) in every run.

Category: **Robotics & Medical**. The laser, the eye and the arm are simulated models; the network that carries their signals is QNX code running on QNX 8.0.

## The problem

In a laser eye procedure everything depends on one message: where the eye is now. It travels through software (tracker, relays, controller) and shares that path with ordinary traffic. Two things go wrong:

- **It is late:** the eye's position waits behind ordinary messages at some node, and the laser fires where the eye was, not where it is.
- **It is lost:** a node on the path dies or hangs, and the laser goes on firing because nobody told it the eye moved.

## Platform

| | |
|---|---|
| QNX | QNX Software Development Platform 8.0 (`uname -a`: `QNX qnx-a64 8.0.0 2026/06/05-16:21:14EDT QEMU_virt aarch64le`) |
| Target | QEMU `virt`, Cortex-A57, aarch64le, 2 CPUs (`-smp 2`), 1 GB, software emulation (TCG) on a Mac, without `-icount`. The network nodes are pinned to CPU 0; with `-smp 1` the flood takes the only CPU and the guest stops answering; with `-icount` the guest stalls far more often |
| Toolchain | `ntoaarch64-gcc` (GCC 12.2.0) from the SDP, run inside a Docker container (`docker-mac/`) |
| Host tools | `make`, `cc`, Ruby (panel and reports), Python 3 (telemetry check) |

## How it works

```
 source ──▶ relay A ──▶ relay B ──▶ sink ──▶ books: on time / late / lost / dropped
   ▲           ▲           ▲          ▲  │
   └──── start, restart: supervisor ──┘  └─ snapshot ─▶ telemetry ─TCP 8000─▶ host panel
```

| Process | Role | QNX features used |
|---|---|---|
| `source` | Issues signals of three classes; takes commands `flood on`, `flood off`, `mute`, `restore`, `stop` | resource manager at `/dev/signal-source`, message passing, `TimerTimeout` on every send |
| `relay` (×2) | Receives a signal, stamps it, forwards it; the more urgent waiting signal leaves first | `name_attach` channels, `SCHED_FIFO` priorities per class, priority inheritance, CPU pinning |
| `sink` | Records arrivals, checks deadlines, keeps the books of every signal, holds the network state | `MsgReceive` with a timeout on the URGENT pulse, `_PULSE_CODE_DISCONNECT`, POSIX shared memory |
| `supervisor` | Starts the nodes, learns of a node's death, restarts it within a limit | `posix_spawn`, `waitpid`, a channel with `_NTO_CHF_COID_DISCONNECT` |
| `telemetry` | Serves the network state and latency statistics to the host panel | low priority, never blocks the network |
| `stall-probe` | Priority-31 thread that reports when the whole guest stopped | absolute `CLOCK_MONOTONIC` sleeps |
| host panel | Shows the network, the classes, latencies, restarts, and buttons on the Mac | runs outside QNX |

### Signal classes

| Class | Deadline | Handling |
|---|---|---|
| URGENT | 31 ms | highest priority (30); also a steady pulse, so silence is itself information; never dropped |
| COMMAND | 62 ms | middle priority (20); dropped only when it has nowhere to go, and counted |
| BACKGROUND | 124 ms | lowest priority (12); dropped first under overload, and every drop is counted |

### Network states

| State | When |
|---|---|
| INIT | started, no URGENT pulse yet |
| NORMAL | every class arrives in time |
| DEGRADED | BACKGROUND or COMMAND late or dropped; URGENT in time |
| SAFE | the URGENT pulse is missing or late: the path is broken |
| RECOVERING | a node was restarted; waiting for several URGENT in time in a row |
| LOCKED_SAFE | restart limit reached; the path stays broken until an operator acts |

Any fault leads to SAFE, and only URGENT signals arriving in time lead out of it.

### Books that survive a kill

In the live network the source closes issued numbers while it runs, so a run has no length limit. The books of each node (the source's issued numbers, the sink's ledger, each relay's dropped list) live in POSIX shared memory. A node restarted by the supervisor continues the dead node's books, so numbers never repeat and the totals cover the whole run. A restarted source also takes back the dead source's mode (flood or mute). What does not survive a kill: the queue of a killed relay (counted as lost) and the sink's network state (back to INIT).

## Build and run

### Prerequisites

1. QNX SDP 8.0 installed in your home directory (`~/qnx800`) with a valid license.
2. The build container, from `docker-mac/`:
   ```sh
   cd docker-mac
   ./docker-build-qnx-image.sh
   ./docker-create-container.sh   # creates and starts the container "qnx-build"
   ```
3. A QNX 8.0 aarch64le guest in QEMU with SSH on `127.0.0.1:2222` and port 8000 forwarded, and your key `~/.ssh/id_ed25519` authorized for `root`:
   ```sh
   ssh -p 2222 -i ~/.ssh/id_ed25519 root@localhost uname -a
   ```

Linux, Windows (WSL2) or a real board: see [PLATFORMS.md](PLATFORMS.md).

### Commands

| Command | What it does |
|---|---|
| `make` | Builds every program for aarch64le in the container into `build/` |
| `make test` | Host unit tests of the shared logic in `src/common` and of the host tools |
| `make upload` | Builds and copies the programs to `/tmp` on the guest |
| `make scenarios` | Runs scenarios S1–S4 on the guest and prints a pass/fail table |
| `make measure` | 34 calm and 34 flooded runs; latency percentiles per class and hop |
| `make run-long-live` | The live network for 10 minutes with two floods, mute and restore |
| `make run-live-restart` | 5 minutes under the supervisor; relay A, relay B, sink, and source each killed once |
| `make panel-check` | Presses the panel buttons against the live network |
| `make run-arm-stop` | 34 calm and 34 flooded runs of the simulated arm: "person in" at a random moment of the approach to the eye; delay to the brake, reaction and braking path, whether the arm stopped short of the eye |
| `make run-laser` | `LASER_N` runs (default 1) each in calm, flood, kill, kill-move, shake and shake-flood (`LASER_MODES`) of the retinal laser procedure (see "Laser procedure" below): 25 spots from the treatment pose, the eye moving at a random moment; the time the laser stays allowed to fire after the move against the 31 ms URGENT deadline; in shake and shake-flood the eye shakes all the time and the aim follows it through every pulse; the series needs at least 5 pulses fired while the eye moved |
| `make replay-rrd` | Writes `build/replay/ours-flood-11.rrd`: a Rerun replay of one real run, `ours-flood-11` from the planned-stop series of 2026-11-25, kept in `replay/kept-run/`. In that series "person in" comes when the tool is 32.75 mm from the eye, so that with no delay the arm rests at a planned point 7.75 mm from it (the 31 ms URGENT deadline times the approach speed of 250 mm/s); in this run our network under flood stops the arm 0.84 mm past that point, timed from "person in". Fails if the arm model and the run log differ by more than 0.01 mm in any frame. Rerun 0.44.0 is pinned in a venv under `build/replay/` |
| `make replay-view` | Opens that replay in a Rerun window (listening on 127.0.0.1 only) and plays the take in a loop: the approach 10 times slower, from 20 ms before "person in" 50 times slower; Space pauses. Snapshots: [the first shot](evidence/replay-ours-start.png), [the arm at rest](evidence/replay-ours-stop.png) |
| `make laser-replay-a-rrd` | Writes `build/replay/laser-eye-moved.rrd`: a Rerun replay of one real laser procedure run in which the eye moved while a spot was being fired, kept in `replay/kept-laser/`; fails if the run log breaks one of its checks or a frame is not at 15 times its real time (see "Laser procedure", "Replay") |
| `make laser-replay-a-view` | Opens that replay in a Rerun window (127.0.0.1 only), paused just before laser start; Space plays |
| `make laser-replay-b-rrd` | The same for `build/replay/laser-kill-move.rrd`: one real run with relay B killed and the eye moving while it is dead |
| `make laser-replay-b-view` | Opens that replay the same way |
| `make laser-replay-c-rrd` | The same for `build/replay/laser-shake.rrd`: one real run in which the eye shakes the whole procedure and the laser fires during microsaccades; also fails if the miss, the miss without tracking or the moving shots recomputed from the eye model disagree with the run's own check |
| `make laser-replay-c-view` | Opens that replay the same way |
| `make laser-replay-c-view-retina` | Opens scene C with the retina panel alone between the caption and the clock, for a full-screen take |
| `make laser-replay-c-view-spots` | The same with the spots seen from the laser head and the signal path under them alone |

Other targets (`run`, `run-flood`, `run-kill`, `run-lock`, `run-stop`, `run-source`, `run-dev`, `run-telemetry`, `run-flood-hang`, `run-hold-urgent`, `run-long-flood`) each check one fault or load case. `scripts/series.sh N TARGET` runs a target N times and keeps every run's log under `build/series/`. Every target prints `PASS` or `FAIL` and exits non-zero on failure.

### Laser procedure

Every millisecond of the laser and the shutter timer in this section was measured on the emulated guest (QEMU, software emulation on a Mac); none was measured on target hardware.

What the emulator can and cannot show: the logic is checked in full, and it does not depend on the machine. No spot is fired twice, none while the eye moves, every signal is accounted for, and the shutter closes when a relay dies. The absolute milliseconds, and the timer's margin to the deadline, depend on the machine. They include the emulator and the load of the Mac, and they must be measured again on the target hardware.

Besides stopping short of the eye, the simulated arm can do a job there: retinal laser treatment on a fixed pattern, the way pattern lasers with eye tracking work. `arm treat` brings the arm to a treatment pose 30 mm from the eye, where it holds the laser head still. A scanner inside the head places 25 spots (5 × 5, 400 µm apart), each one a 20 ms pulse with 30 ms between pulses, so the arm does not move between spots. The sink opens the shutter only while the head rests in place, the network state lets the arm move, the eye has not moved, and an URGENT issued within the last 31 ms showed the eye steady. "eye moved" closes the shutter at the moment its URGENT arrives. A spot whose pulse was cut is not fired again, because a double dose is worse than a missed spot. When the shutter may open again, the procedure goes on with the next spot.

The last condition matters when a relay dies: the network state changes only about 1.5 s later, and without that condition the first version fired spots on an eye that had moved while nothing reached the sink (QNX_EVIDENCE.md, "the retinal laser procedure").

On a silent link a timer closes the shutter, not the arm model's 2 ms step, because a step can come late on a busy or emulated machine. The sink keeps one absolute `CLOCK_MONOTONIC` timer (`timer_create` with a pulse). For each newer URGENT, the receive thread re-arms it to that URGENT's issue time plus 31 ms, minus a lead of two clock ticks (2 ms). When it fires, a thread at URGENT priority closes the shutter if no newer URGENT has come. A tolerance below the tick, set with `TIMER_TOLERANCE` before the timer is first armed, makes it a high-resolution timer, so its expiry is not aligned to the tick. On the emulated guest it still fires up to about 1.3 ms late, and the lead covers that. A pulse begins only if the timer is not due before the next step, so the timer does not cut a pulse that has just begun. The model step closes the shutter only if the timer has not.

Commands on `/dev/signal-source`: `arm treat`, `laser start`, and `eye moved` / `eye steady`, which are the same commands as `person in` / `person out`; `eye drift <um_per_s> <angle_deg>`, `eye jump <dx_um> <dy_um>`, `eye shake <seed>` and `eye shake off` (see "Following the eye" below).

```
make run-laser LASER_N=1
```

This runs once each in calm, flood, kill, kill-move, shake and shake-flood; `LASER_MODES` picks fewer. In kill relay B is killed 600 ms after the start. kill-move kills it the same way, and the eye then moves 650–1200 ms after the start, always while relay B is dead (the supervisor holds its restart for 2 s), so the sink never hears the move and only the silence can close the shutter. In the other modes the eye moves at a random moment 100–1200 ms after the start. In every mode it is steady again 300 ms later. The main check is how long the laser stayed allowed to fire after the eye moved: the time the shutter was free to open, also in the pause between pulses, from the moment the source took "eye moved" to "eye steady" (to 300 ms after "eye steady" when the sink never heard the move). The sink prints the intervals it allowed on the guest clock, and the scenario adds them up against the source's event time; above 31 ms the run fails. Pulse time after the move alone could not show a slow signal: a pulse lasts 20 ms, and a move in the pause between pulses gives 0 ms however late the sink acts on it. Pulse time is still printed and checked, for reference. For each move it hears, the sink also prints how long the URGENT took from issue to arrival and how long the laser stayed allowed after the move. A run also fails when there is no `laser done`, when a spot was fired twice, when the sink's books are not `unaccounted 0`, or when a silence closed the shutter later than the deadline or by the model step instead of the timer. Each closure by the shutter timer is printed with its time and placed against "laser start", "laser done" and "stop". A closure inside the pattern fails the run unless it is excused by the rule late signals get (`qnx-late-check.sh closes`): its way, from the issue of the newest URGENT to the closure, met a fault the run caused (relay B killed), or the guest stalls the probe saw on that way cover how much longer than one URGENT period (20 ms) the silence lasted. In kill and kill-move at least one closure must come. From a calm run on 2026-12-07, on the emulated guest:

```text
sink: laser shutter closed during spot 22: eye moved, exposure after the move 2.9 ms (limit 31 ms)
sink: laser done: 25 spots, 24 full, 1 cut, none twice, none while the eye moved; max exposure after a move 2.9 ms (limit 31 ms)
```

From a kill-move run on the same day, on the emulated guest. The eye moved while relay B was dead; the sink did not hear it, and the source's clock shows no pulse after the move:

```text
sink: shutter timer at priority 30, fires 2.000 ms (two clock ticks) before the URGENT deadline of 31 ms, high resolution (tolerance 0.100 ms)
sink: laser held before spot 15: no word from the eye tracker for 30.2 ms (limit 31 ms), closed by the shutter timer
sink: laser done: 25 spots, 25 full, 0 cut, none twice, none while the eye moved; no eye movement reached the sink
laser: eye moved at source event_ns 7377995676000; pulse time in the 300 ms after it 0.0 ms
```

**Following the eye.** An eye under a laser is never still. It trembles, drifts and makes small quick jumps (microsaccades) all the time, and now and then a large saccade. Navigated retinal lasers track the eye and move the aim with it. They shut off only when the eye moves in a way they cannot follow. The procedure here fires during the eye's motion and stops only when it could not keep the aim on its spot. The source simulates the eye: positions are in µm on the retina, x and y, as an offset from where the eye was at "laser start" (about 0.29 mm on the retina per degree of eye rotation, the standard schematic eye). `eye shake <seed>` adds three motions, every number of them taken from the seed, so a run can be computed again outside the source:

- a tremor: a sine of 80 Hz and 1 µm on each axis;
- a wandering drift: 300 µm/s (about 1°/s), turning to a new random direction every 100–300 ms;
- microsaccades: one starts 150–350 ms after the one before (about 4 a second), 50–250 µm long, 15–30 ms, in a random direction.

"eye moved" is a large saccade: the vector set by `eye jump`, over 30 ms (1000 µm tops at about 52 µm/ms). Every saccade moves smoothly: L × (1 − cos(π·s/D)) / 2 at time s of its duration D, so its top speed π·L / (2·D) comes at its middle, 2.6–26 µm/ms for the microsaccades. `eye drift` (a constant drift) still works.

While the laser is asked for, the source issues an extra URGENT with the eye position every 2 ms, from its own periodic QNX timer (`timer_create`, high resolution with `TIMER_TOLERANCE`). The guest's clock tick is 1 ms (`ClockPeriod()`). These are ordinary URGENT signals: numbered, passed along the chain, closed and accounted for like the others, and the URGENT schedule every 20 ms does not change. With them, a run carries about ten times as many URGENT. In calm and flood (2 runs each) the median from issue to arrival stayed at 0.5–0.7 ms and no URGENT was late. The sink keeps the two newest positions and predicts the eye at their speed. The aim is the spot plus that prediction, set again by the receive thread as soon as a position arrives and by the model on every 2 ms step, also during a pulse; the scanner holds the last aim until the next update.

The gate closes only when the aim could miss: the expected miss is the eye's speed times the age of the newest position plus 2 ms (the wait for the next one), and the shutter closes when it is over 50 µm. It counts as if the prediction did not help until the next position, so it errs on the safe side. With a position about 1 ms old that is about 16 µm/ms: the slower microsaccades are fired through, the faster ones and the large saccade close the shutter (`eye moving fast`, with the expected miss). The aim must stay within 50 µm of the eye: a quarter of a 200 µm spot and an eighth of the 400 µm spacing. The other conditions of the gate did not change.

In `shake` (as calm) and `shake-flood` (as flood) the scenario writes `eye shake <random seed>` after "laser start" and a 1000 µm jump in a random direction for "eye moved". The source prints its eye model with every turn and microsaccade when it stops; the sink prints every aim update of each pulse (`sink: laser aim NN: T:X,Y ...`). The check outside the sink computes the eye again every 0.1 ms over each full pulse and takes the largest distance from the aim then in force. It must be at most 50 µm in the shake modes and 0 in the others, where the eye stays still. A moving shot is a full pulse with at least 2 ms of the eye faster than 1000 µm/s; each must stay within 50 µm. A run has only about 5 microsaccades over its 1.5 s pattern, so the series, not each run, needs at least 5 moving shots. `laser-run` lines end in `moving_shots`, `moving_err_um`, `aim_err_um`, `untracked_um`, `fast_closes` and `eye_sample_ms`. In the series of 2026-12-10 on the emulated guest (4 runs in each of the six modes, all passing; QNX_EVIDENCE.md, "firing while the eye moves") the 8 shake runs fired 25 moving shots (2–4 per run). The aim error was 15.9–45.4 µm, against 847–1477 µm without tracking, and the shutter closed for fast motion 1–3 times per run. In the other modes the aim error was 0. Two shake runs first failed on shutter closures that the guest stops seen do not explain (see "Known limitations") and passed when repeated.

```text
laser: eye shake seed 2576265841
source: eye model shake seed 2576265841 start_ns 118578537210992 end_ns -1 tremor_hz 80 tremor_um 1.000 phase_x 5.632899301 phase_y 1.020201978 wander_um_s 300 turns 12 micros 9
sink: laser held before spot 09: eye moving fast, expected miss 93.0 um (limit 50 um), 34734 um/s
laser: moving shots 4 (full pulses with at least 2 ms of the eye over 1000 um/s), aim error max over them 26.3 um
laser: aim error max 26.3 um (limit 50)
laser: aim error without tracking max 1476.8 um
```

Scenes A and B below were recorded before the eye shook; scene C replays shake run 1 of the series above (the lines above are from run 2).

**Replay.** Three runs of the procedure, recorded on the emulated guest on 2026-12-08 and 2026-12-10 and kept in `replay/kept-laser/`, can be watched in Rerun. All are slowed down 15×, a recorded run on the emulated guest; the spots are drawn on the visible surface of the eye. Every frame is on screen at exactly 15 times its real time, before, during and after each event, waits included; nothing is sped up or skipped. A line in the corner always says "Slowed down 15×" and the real time from laser start in ms. The camera does not move: one close-up of the arm's laser head at the treatment pose, 30.07 mm from the eye; next to it the 25 spots as seen from the head, and the signal path from source through relay A and relay B to sink. The spots turn red one by one while their pulse runs and dark orange when it is done, and a thin red line marks the beam. A spot cut short turns yellow and is crossed. When the eye moves it is drawn shifting 3 mm sideways in 20 ms of real time (0.3 s on screen), with a red flash, a red contour and an arrow labelled "eye moved" that stay while it is away; it goes back in 20 ms, ending at the moment the source says it is steady.

Scene A, the eye moves during a pulse (calm run 2 of the series of 02:50, no fault injected):

```
make laser-replay-a-view
```

The eye moves 1161.6 ms after laser start, while spot 23 is being fired. The sink closes the shutter 2.9 ms after the move, spot 23 is cut short, and the caption says so. While the eye is away the laser waits ("waiting for the eye to be steady"). When the eye is steady the pattern resumes at spot 24 and ends with 25 spots, 24 full, 1 cut, none fired while the eye moved. The take is 27.5 s on screen: 1.83 s of real time times 15. Snapshots: [eye moved, shutter closed](evidence/laser-replay-a-moved.png), [done](evidence/laser-replay-a-done.png).

Scene B, relay B killed (kill-move run 1 of 17:31):

```
make laser-replay-b-view
```

The captions follow the log: relay B is killed and turns red; 30.2 ms with no word from the eye tracker, and the sink's QNX timer closes the shutter and cuts spot 14 short; the eye moves 124 ms later, and the message about it is lost with relay B (the shutter is already closed). While relay B is dead the line "relay B down: the laser waits for the network" stays on screen. The sink's network goes SAFE; the supervisor restarts relay B, the network goes RECOVERING and then NORMAL, the pattern resumes at spot 15, and it ends with 25 spots, 24 full, 1 cut, none fired while the eye moved. The take is 52.3 s on screen: 3.49 s of real time times 15. Snapshot: [relay B down, the laser waiting](evidence/laser-replay-b-waiting.png).

Every time and number shown comes from the run's log. Each replay checks its log first and refuses to draw if a pulse or an allowed interval falls inside the eye's move. The one exception is scene A's spot 23, and only because the sink logged it: that pulse was already running when the eye moved, and it ran on 2.9 ms after the move, under the 31 ms URGENT deadline. `make laser-replay-a-rrd` and `make laser-replay-b-rrd` write the recordings and read them back to check them against their logs.

Scene C, the eye shakes the whole procedure (shake run 1 of the series of 2026-12-10 02:24, no fault injected):

```
make laser-replay-c-view
```

The eye never holds still: an 80 Hz tremor of 1 µm, a drift of 300 µm/s that turns 11 times, 10 microsaccades and one large saccade of 1000 µm in 30 ms, mostly sideways (-951, -309 µm). The source sends the eye's place every 2 ms and the sink sets the aim again on every sample, also in the middle of a pulse. The left panel is the retina as the laser head's scanner sees it, to scale in µm and at one scale for the whole take. The 25 spots are rings of 50 µm, the aim limit, and they ride on the eye as the source's model moves it. Each pulse leaves a trail: the spot plus the aim held then, less the eye then, every 0.1 ms, which is where the beam really went on the retina; it grows during the pulse and then moves with the retina. A grey cross shows where an aim without tracking would have hit. On the right, as in scenes A and B, are the 25 spots seen from the laser head and the signal path under them (it stays blue, the sink green NORMAL: no fault is injected). The eye there turns about its centre by the model's angle (the offset over 290 µm per degree); the turn is drawn 5× larger so it can be seen, and the panel's title says so: "the 25 spots, seen from the laser head (eye rotation drawn 5× larger)". The retina panel is to scale. Three shots fire while the eye is in a microsaccade (at least 2 ms of the pulse with the eye over 1000 µm/s): spots 04, 13 and 25. During each, a blue contour in the spots view surrounds the pupil with "firing while the eye moves", the spot's ring turns blue with its miss beside it, and the caption gives the eye's speed and the miss, for spot 04 "spot 04 fired while the eye moved 12484 µm/s: miss 29.8 µm (limit 50)". The large saccade starts 280.9 ms after laser start, between two pulses. The sink keeps the laser closed once because the expected miss, the eye's speed times the age of its newest position plus 2 ms, is over 50 µm (95.9 µm): a red contour in the spots view, "eye too fast: expected miss 95.9 µm over 50, shutter closed", and the speed line in the legend turns red. The sink's line gives this close without a time, so the replay places it on the model eye where its mean speed over 2 ms reaches the speed the sink logged, and says so in `replay/kept-laser/README.md`. The pattern resumes at spot 07 and ends with 25 spots, 25 full, 0 cut: moving shots 3, miss at most 29.8 µm, against 1353.4 µm without tracking. The take is 27.3 s on screen: 1.82 s of real time times 15. `make laser-replay-c-view-retina` opens the retina alone and `make laser-replay-c-view-spots` the spots view with the signal path, filling the space between the caption and the clock, for a full-screen take; the retina's visible area has the shape of that space on a full screen. The caption in scene C keeps two lines: the line on what is replayed is this paragraph. Snapshots, the viewer full screen: [spot 04 fired during a microsaccade, its trail in its ring](evidence/laser-replay-c-moving.png), [the retina alone, the same moment](evidence/laser-replay-c-retina.png), [the large saccade, shutter closed for the expected miss](evidence/laser-replay-c-closed.png), [the spots view and the signal path alone, the same moment](evidence/laser-replay-c-spots.png). Before drawing, `make laser-replay-c-rrd` computes the eye again from the source's printed model (the same formulas as the source), the miss over every full pulse every 0.1 ms against the aim held then, the moving shots and the miss over them, and it refuses to build unless all of them agree with the run's own check (to 0.1 µm, the count exactly).

### The live network with the panel

On the guest:

```sh
export SIGNAL_QUIET=1 SIGNAL_TELEMETRY=1
/tmp/telemetry > /tmp/telemetry.out 2>&1 &
/tmp/sink 64 1500 > /tmp/sink.out 2>&1 &
/tmp/relay signal-relay-b signal-sink > /tmp/relay-b.out 2>&1 &
/tmp/relay signal-relay-a signal-relay-b > /tmp/relay-a.out 2>&1 &
/tmp/source live signal-relay-a > /tmp/source.out 2>&1 &
```

On the Mac:

```sh
ruby scripts/host-panel.rb      # opens http://127.0.0.1:8765
```

Use the buttons, or write a command on the guest: `echo 'flood on' > /dev/signal-source`. Stop with `echo stop > /dev/signal-source`; the sink then prints its summary and `sink: unaccounted 0`.

## Scenarios and requirements

| Scenario | What happens | Checked |
|---|---|---|
| S1 | calm network | R1 URGENT on time, R3 latency per class, R4 nothing unaccounted |
| S2 | BACKGROUND flood faster than the chain can carry | R2 URGENT on time under flood, R4, R5 the more urgent signal leaves first |
| S3 | relay B killed, relay B stopped, source killed, K crashes, URGENT silent | R6 time to SAFE, R7 time to recovery, R8 books after a fault, R9 LOCKED_SAFE |
| S4 | panel and telemetry killed during a run | R10 the network does not notice |

## Security policy

The nodes are written to run under a QNX security policy (secpol); the working image used for the results below has none, and a second image is built with one.

- The supervisor and the guest scripts start each node with its own secpol type. After its setup a node moves to its `__run` type and prints it, for example `sink: security type nerve_sink_t__run`.
- On the image with the policy the network passes all 24 targets of the full list, with no refusals.
- Four tries outside the policy are refused: a relay and a source started straight from the shell in a `__run` type (`on: Operation not permitted`), a relay taking another relay's name (`could not register the name: Permission denied`), and a source started in the sink's type (`attaching /dev/signal-source failed: Operation not permitted`).
- `secpolmonitor` shows the reason for each refusal: the type and the ability or rule it lacks.

## Results

From one build on the working image, 2026-12-03 23:16 – 2026-12-04 00:21 (+06); earlier runs with their full output are in [QNX_EVIDENCE.md](QNX_EVIDENCE.md):

- **Five minutes, four kills under flood** (`make run-live-restart`, three times in a row, all pass): every node restarted once, `unaccounted 0`; in the first run issued URGENT 14140, COMMAND 367, BACKGROUND 205354, all accounted or waiting to be closed.
- **Ten minutes of the live network** (`make run-long-live`): 177030 signals, `unaccounted 0`, no late URGENT.
- **Scenarios** (`make scenarios`, five times in a row, all pass): S2 URGENT median 0.95–1.00 ms under flood, slowest 2.6 ms against a 31 ms deadline.
- **Latency** (`make measure`, 34 runs each): URGENT median 0.88 ms calm, 0.84 ms under flood.
- **URGENT never waits behind a send already under way**: each relay sends URGENT from its own thread; of the URGENT that arrived during a BACKGROUND send, all were sent before that send ended.
- **Arm stop** (`make run-arm-stop`, 34 calm and 34 flooded runs): the arm stops before the eye in 34 of 34 runs, calm and under flood. Delay from "person in" to the brake, median / worst: 1.003 / 2.043 ms calm, 0.754 / 1.100 ms under flood. Checked again after the image rebuild on 2026-12-05 (`ARM_N=4`): 4 of 4 and 4 of 4, under flood 0.746 / 0.889 ms.
- `make test`: 1381 checks pass.

## Known limitations

- The guest runs under software emulation and stops as a whole when the Mac does not give QEMU a core: over 300 s idle the stall probe saw 115–1126 stops over 5 ms depending on what else the Mac was doing, the worst 78 ms; with all Mac cores busy, 626 in 60 s (`scripts/stall-host.sh`). A late URGENT or COMMAND is excused only when the stops on its way can cover how late it was; any other late signal fails the check.
- The guest sometimes stops as a whole under emulation; the checks then restart it and run the target again.
- A shutter closure in a kill run is excused for the whole time the run's fault is marked, from the kill of relay B until its restart is seen after the pattern, whether or not the kill caused it; late signals in that window are excused the same way.
- COMMAND still waits behind a BACKGROUND send already under way in a relay; only URGENT has its own forward thread.
- If the next node takes a signal and then never answers (stopped, not dead), the sending thread of source cannot be freed by its time limit. source still ends its run and gives up on the manifest; the process finishes exiting when that node dies.
- Both ends of the network are simulated.
- Occasionally a calm laser run fails on shutter closures during the pattern that no guest stop over 5 ms seen by the stall probe explains (1 of 4 calm runs on 2026-12-09: 16 closures, the shutter timer itself up to 7.813 ms late). Every URGENT still arrived in time, and in that run the laser was never allowed to fire longer than 1.8 ms after the eye moved. The cause is not known; the log does not keep each URGENT's issue and arrival time. The same happened to one drift laser run in the series of 2026-12-09 22:38 and to its first repeat (11 and 1 such closures; the source issued URGENTs with 23 and 9 gaps over 25 ms); the second repeat passed. In the series of 2026-12-10 02:24, with an eye sample URGENT every 2 ms, it happened to 2 of 24 runs (shake 2 and shake-flood 4: 4 and 7 such closures); both passed on their first repeat. See [QNX_EVIDENCE.md](QNX_EVIDENCE.md).
- Tested only on macOS with QEMU. Linux, Windows (WSL2) and real boards are described in [PLATFORMS.md](PLATFORMS.md) and not tested; no times were measured on hardware.

## Repository layout

```
src/common/      shared logic, no QNX headers, tested on the host
src/source/      source and its resource manager
src/relay/       relay
src/sink/        sink and the books
src/supervisor/  supervisor
src/telemetry/   telemetry server
src/stall-probe/ guest stall probe
src/latency-report/  host latency report
scripts/         guest checks (qnx-*.sh), host panel, scenario report
tests/           host tests and fixtures
docker-mac/      build container
evidence/        panel screenshot, replay snapshots
replay/          the runs kept for the replays (arm stop, laser procedure)
QNX_EVIDENCE.md  what ran on QNX, with output
PLATFORMS.md     Linux, Windows (WSL2) and real boards; the guest address variables
```

## License

[Apache License 2.0](LICENSE). The `Dockerfile` in `docker-mac/` keeps its original maintainer label from BlackBerry QNX.
