# NERVE: a retinal laser that keeps its aim on a shaking eye, on QNX 8.0

A laser fires 25 spots onto the retina while the eye never stays still: it trembles, drifts and twitches several times a second. NERVE is the real-time network that carries the eye's position to the laser and decides, every few milliseconds, whether the laser may fire. The eye's position reaches the laser every 2 ms, the aim follows it, and the shutter closes as soon as the eye moves faster than the network can follow. It closes within the 31 ms deadline even when a node on the signal path is killed.

What the runs on QNX 8.0 show (emulated guest in QEMU):

- **Firing on a moving eye.** 25 shots were fired while the eye was in mid-twitch, every one within 50 µm of its spot (the worst 45.4 µm). Without tracking, the same pattern would have missed by up to 1.5 mm.
- **A dead node does not blind the laser to danger.** A relay on the path is killed during the procedure and the eye moves while it is dead. The sink notices the silence and a kernel timer closes the shutter; no spot is fired on a moved eye.
- **No signal disappears silently.** Every signal ends as on time, late, lost or dropped, and the books balance (`unaccounted 0`) in every run.

Category: **Robotics & Medical**. The laser, the eye and the arm are simulated models; the network that carries their signals is QNX code running on QNX 8.0.

## What the simulation assumes

The patient's head is held (a chin and forehead rest). The eyeball is not held mechanically: instead of fixing it, the network tracks its motion and stops the laser when it cannot follow. Mechanical fixation of the eye has published side effects. In femtosecond laser cataract surgery, a suction ring holds the eye during the laser step. The suction ring came off in 2% of the first 100 procedures in one series [1] and in 2.5% of a group of 4000 eyes [3]. Subconjunctival haemorrhage followed in 34% (conjunctival redness or haemorrhage) [1] and in 71 of 162 eyes (43.8%) [2]. The eye pressure rises while the ring holds the eye: in 205 eyes the median went from 17 to 26 mmHg, a rise of 9 mmHg, and the authors name the suction docking as the primary contributor [4]. These numbers are for suction-ring fixation in femtosecond laser cataract surgery, not for every eye laser.

The simulated eye trembles, drifts, makes microsaccades and saccades, and blinks; its microsaccades come about twice as often as in a normal fixating eye, to test the aim under more movement than a patient usually makes. A blink lasts 200–320 ms in the model, the range between two measurements of spontaneous blinks (about 200 ms [5], about 320 ms [6]); people at rest blink about 17 times a minute [7], so a procedure of about 2 s meets a blink now and then. While the lid is down the eye goes on moving, the tracker says it cannot see it, and the laser does not fire.

## The problem

In a laser eye procedure everything depends on one message: where the eye is now. It travels through software (tracker, relays, controller) and shares that path with ordinary traffic. Two things go wrong:

- **It is late:** the eye's position waits behind ordinary messages at some node, and the laser fires where the eye was, not where it is.
- **It is lost:** a node on the path dies or hangs, and the laser goes on firing because nobody told it the eye moved.

## Watch it

Five real runs of the laser procedure, recorded on the emulated guest and replayed in Rerun 15 times slower than real time. Every time and number on screen comes from the run's log. The replays run on the Mac alone (Python 3 and `cc`; Rerun is installed into a venv under `build/replay/` on first use).

| Scene | What you see | Command |
|---|---|---|
| A | The eye jumps during a pulse; the shutter closes 2.9 ms later and that spot is not fired again | `make laser-replay-a-view` |
| B | Relay B is killed; after 30.2 ms with no word from the eye tracker the sink's QNX timer closes the shutter; the eye then moves unheard and nothing is fired on it | `make laser-replay-b-view` |
| C | The eye shakes the whole procedure; the aim follows it and three spots are fired mid-twitch, the worst 29.8 µm off | `make laser-replay-c-view`, or `make laser-replay-c-view-spots` / `make laser-replay-c-view-retina` for one panel full screen |
| D | The eye shakes and relay B dies mid-procedure; after 29.9 ms with no word from the eye tracker the QNX timer closes the shutter, the eye makes a 1001 µm saccade the sink never hears, relay B is restarted, and the first three shots after it land in their rings again, the worst 7.8 µm off | `make laser-replay-d-view`, or `make laser-replay-d-view-spots` / `make laser-replay-d-view-retina` for one panel full screen |
| E | The eye shakes and blinks; the lid hides it for 241.2 ms, the tracker reports it not visible and the shutter closes 1.3 ms after the blink began, cutting the spot being fired; the laser waits under the lid, and after the blink the first three shots land in their rings, the worst 3.2 µm off | `make laser-replay-e-view`, or `make laser-replay-e-view-spots` / `make laser-replay-e-view-retina` for one panel full screen |

![Scene C: spot 04 fired while the eye is in a microsaccade; left the retina with the beam's trail inside the 50 µm ring, right the spots seen from the laser head and the signal path](evidence/laser-replay-c-moving.png)

Details of each scene: [LASER.md](LASER.md), "Replay".

## How it works

```
 eye tracker ──▶ source ──▶ relay A ──▶ relay B ──▶ sink: aim, laser gate, shutter timer, arm model
 (simulated, in source)                               ├─ books: on time / late / lost / dropped
 supervisor: starts and restarts every node           └─ snapshot ─▶ telemetry ─TCP 8000─▶ host panel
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

The sink marks the path broken (SAFE) after 1.5 s without an URGENT. The laser does not wait for that: its own timer closes the shutter when no URGENT has come for 29 ms.

Any fault leads to SAFE, and only URGENT signals arriving in time lead out of it.

### Books that survive a kill

In the live network the source closes issued numbers while it runs, so a run has no length limit. The books of each node (the source's issued numbers, the sink's ledger, each relay's dropped list) live in POSIX shared memory. A node restarted by the supervisor continues the dead node's books, so numbers never repeat and the totals cover the whole run. A restarted source also takes back the dead source's mode (flood or mute). What does not survive a kill: the queue of a killed relay (counted as lost) and the sink's network state (back to INIT).

## The laser procedure

The arm holds the laser head 30 mm from the eye, and a scanner fires 25 spots (5 × 5, 400 µm apart), each a 20 ms pulse.

- **The eye shakes.** It trembles, drifts and makes small jumps several times a second, and once a large saccade. The source simulates it and sends its position as an URGENT signal every 2 ms.
- **The aim follows.** The sink predicts the eye from its two newest positions and moves the aim on every new position, also in the middle of a pulse.
- **The shutter closes when the aim could miss.** The expected miss is the eye's speed times the age of the newest position plus 2 ms. Over 50 µm the shutter closes; the slower microsaccades are fired through.
- **Silence closes it too.** A QNX timer in the sink closes the shutter 29 ms after the newest URGENT was issued if no newer one came, before the 31 ms deadline. This is what protects the eye when a relay dies.
- **No spot twice.** A pulse that was cut is not fired again; the pattern goes on with the next spot.

```
make run-laser LASER_N=4
```

This runs the procedure four times in each of six modes: calm, flood, a killed relay, a killed relay while the eye moves, and the shaking eye with and without flood.

Full description, the eye model, logs and history: [LASER.md](LASER.md).

## Platform

| | |
|---|---|
| QNX | QNX Software Development Platform 8.0 (`uname -a`: `QNX qnx-a64 8.0.0 2026/06/05-16:21:14EDT QEMU_virt aarch64le`) |
| Target | QEMU `virt`, Cortex-A57, aarch64le, 2 CPUs (`-smp 2`), 1 GB, software emulation (TCG) on a Mac, without `-icount`. The network nodes are pinned to CPU 0; with `-smp 1` the flood takes the only CPU and the guest stops answering; with `-icount` the guest stalls far more often |
| Toolchain | `ntoaarch64-gcc` (GCC 12.2.0) from the SDP, run inside a Docker container (`docker-mac/`) |
| Host tools | `make`, `cc`, Ruby (panel and reports), Python 3 (telemetry check) |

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
| `make run-laser` | `LASER_N` runs (default 1) each in calm, flood, kill, kill-move, shake, shake-flood, shake-kill and shake-blink (`LASER_MODES`) of the retinal laser procedure (see "The laser procedure" and [LASER.md](LASER.md)): 25 spots from the treatment pose, the eye moving at a random moment; the time the laser stays allowed to fire after the move against the 31 ms URGENT deadline; in shake, shake-flood and shake-kill the eye shakes all the time and the aim follows it through every pulse; in shake-kill relay B also dies mid-procedure and the eye makes its saccade while relay B is dead; the series needs at least 5 pulses fired while the eye moved |
| `make replay-rrd` | Writes `build/replay/ours-flood-11.rrd`: a Rerun replay of one real run, `ours-flood-11` from the planned-stop series of 2026-11-25, kept in `replay/kept-run/`. In that series "person in" comes when the tool is 32.75 mm from the eye, so that with no delay the arm rests at a planned point 7.75 mm from it (the 31 ms URGENT deadline times the approach speed of 250 mm/s); in this run our network under flood stops the arm 0.84 mm past that point, timed from "person in". Fails if the arm model and the run log differ by more than 0.01 mm in any frame. Rerun 0.44.0 is pinned in a venv under `build/replay/` |
| `make replay-view` | Opens that replay in a Rerun window (listening on 127.0.0.1 only) and plays the take in a loop: the approach 10 times slower, from 20 ms before "person in" 50 times slower; Space pauses. Snapshots: [the first shot](evidence/replay-ours-start.png), [the arm at rest](evidence/replay-ours-stop.png) |
| `make laser-replay-a-rrd` | Writes `build/replay/laser-eye-moved.rrd`: a Rerun replay of one real laser procedure run in which the eye moved while a spot was being fired, kept in `replay/kept-laser/`; fails if the run log breaks one of its checks or a frame is not at 15 times its real time ([LASER.md](LASER.md), "Replay") |
| `make laser-replay-a-view` | Opens that replay in a Rerun window (127.0.0.1 only), paused just before laser start; Space plays |
| `make laser-replay-b-rrd` | The same for `build/replay/laser-kill-move.rrd`: one real run with relay B killed and the eye moving while it is dead |
| `make laser-replay-b-view` | Opens that replay the same way |
| `make laser-replay-c-rrd` | The same for `build/replay/laser-shake.rrd`: one real run in which the eye shakes the whole procedure and the laser fires during microsaccades; also fails if the miss, the miss without tracking or the moving shots recomputed from the eye model disagree with the run's own check |
| `make laser-replay-c-view` | Opens that replay the same way |
| `make laser-replay-c-view-retina` | Opens scene C with the retina panel alone between the caption and the clock, for a full-screen take |
| `make laser-replay-c-view-spots` | The same with the spots seen from the laser head and the signal path under them alone |
| `make laser-replay-d-rrd` | The same for `build/replay/laser-shake-kill.rrd`: one real run in which the eye shakes and relay B dies; also fails unless the log has one silence close by the QNX timer inside the fault mark, relay B restarted once, no shot from that close to the first new eye sample, and the miss of the first 3 shots after the restart recomputed from the eye model agrees with the run's own check |
| `make laser-replay-d-view` | Opens that replay the same way |
| `make laser-replay-d-view-retina` | Opens scene D with the retina panel alone between the caption and the clock, for a full-screen take |
| `make laser-replay-d-view-spots` | The same with the spots seen from the laser head and the signal path under them alone |
| `make laser-replay-e-rrd` | The same for `build/replay/laser-shake-blink.rrd`: one real run in which the eye shakes and blinks once; also fails unless the log has the blink, a line "eye not visible (blink)", no close for silence, the gate closed within the URGENT deadline of the blink's start, no pulse begun while the eye was not visible, the pulse cut by the blink the one the sink names, and the miss of the first 3 shots after the blink recomputed from the eye model agrees with the run's own check |
| `make laser-replay-e-view` | Opens that replay the same way |
| `make laser-replay-e-view-retina` | Opens scene E with the retina panel alone between the caption and the clock, for a full-screen take |
| `make laser-replay-e-view-spots` | The same with the spots seen from the laser head and the signal path under them alone |

Other targets (`run`, `run-flood`, `run-kill`, `run-lock`, `run-stop`, `run-source`, `run-dev`, `run-telemetry`, `run-flood-hang`, `run-hold-urgent`, `run-long-flood`) each check one fault or load case. `scripts/series.sh N TARGET` runs a target N times and keeps every run's log under `build/series/`. Every target prints `PASS` or `FAIL` and exits non-zero on failure.

`make run-laser LASER_TRACE=1` also records the QNX kernel trace of each procedure with `tracelogger` and keeps it next to the run's log as `<mode>-NN.kev`; read it with `traceprinter -f <file>` from the SDP.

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

All on the emulated guest; each item gives the date of its series (+06) and the command. Full output is in [QNX_EVIDENCE.md](QNX_EVIDENCE.md).

- **Laser on a shaking eye** (`make run-laser LASER_N=4`, 2026-12-10 02:24): 24 of 24 runs pass; two of them passed on their second try (see "Known limitations"). The 8 shake runs fired 25 shots while the eye moved; the worst miss was 45.4 µm against the 50 µm limit, where the same pattern without tracking would have missed by up to 1476.8 µm. The laser stayed allowed at most 2.1 ms after the large saccade (limit 31 ms). `unaccounted 0` in every run.
- **A killed relay while the eye moves** (kill-move, same series): in 4 of 4 runs the shutter timer closed the shutter, and the laser was allowed 0.0 ms after the eye moved.
- **The eye shakes and relay B dies mid-procedure** (`make run-laser LASER_MODES=shake-kill LASER_N=4`, 2026-12-11 00:32): 4 of 4 runs pass. The shutter timer closed the shutter 29.2–30.5 ms after the last eye sample (limit 31 ms), relay B was restarted, and after the restart the first 3 shots missed by at most 3.4–33.9 µm (limit 50 µm); the whole run 11.5–40.2 µm, without tracking up to 1562.5 µm. No pulse began before the first new eye sample. `unaccounted 0` in every run.
- **The eye blinks** (`make run-laser LASER_MODES=shake-blink LASER_N=3`, 2026-12-11 22:20): 3 of 3 runs pass; the shutter closed 1.3–6.3 ms after each blink began; a pulse under way was cut and not fired again; the first 3 shots after the blink were at most 3.5 µm off.
- **The load of the eye samples** (`make run-laser LASER_MODES="calm flood" LASER_N=2`, 2026-12-10 00:06): 1000–1129 URGENT per run, median from issue to arrival 0.5–0.7 ms, late 0.
- **Arm stop** (`make run-arm-stop`): 2026-12-10 02:30 (`ARM_N=2`), the arm stopped before the eye in 4 of 4 runs, all in the 10 mm margin; 2026-12-08, 34 of 34 calm and 34 of 34 under flood. Delay from "person in" to the brake, median / worst, 2026-11-25 21:38–23:40: 2.472 / 3.903 ms calm, 0.723 / 1.048 ms under flood.
- **Scenarios** (`make scenarios`, 2026-12-10 02:29): `scenarios failed 0`; S2 URGENT 323 of 323 on time under flood, median 1.05 ms against a 31 ms deadline.
- **Ten minutes of the live network** (`make run-long-live`, 2026-11-25): 184680 signals, `unaccounted 0`, every late URGENT or COMMAND inside a guest stall; passed again on 2026-12-08.
- **Five minutes, four kills under flood** (`make run-live-restart`, 2026-11-25): every node restarted once, `unaccounted 0`; issued URGENT 14334, COMMAND 371, BACKGROUND 203850, all accounted or waiting to be closed. On 2026-12-08: 3 of 3 after a first run that failed on three late URGENT.
- **Latency** (`make measure`, 34 calm and 34 flooded runs, 2026-11-25): URGENT median 0.81 ms calm, 0.78 ms under flood, late 0 of 68.
- **URGENT never waits behind a send already under way** (since 2026-11-25): each relay sends URGENT from its own thread.
- `make test` (2026-12-13): 2001 checks pass.

## What's next

- Use more of QNX in the network itself: the High Availability Manager (ham) to watch and restart the nodes in place of our own supervisor, and slogger2 for the nodes' logs in place of text files. The kernel trace (tracelogger) is already used for diagnosis (LASER_TRACE=1).
- Brake the arm on silence by its own timer, as the laser's shutter does, instead of waiting for the network state.
- Model the tracker's own latency in the simulation (camera exposure, image processing, the scanner's mirrors), using the published values in the error budget ([LASER.md](LASER.md), "Error budget from published hardware data").
- Run on real hardware (a Raspberry Pi with QNX 8.0); steps in [PLATFORMS.md](PLATFORMS.md).
- Replace the simulated eye tracker with a real camera.

## Known limitations

- All our times were measured on QNX 8.0 in QEMU under software emulation on a MacBook; they are not representative of real hardware. What does not depend on the machine is checked in full: no spot fired twice, none while the eye was not visible or moving too fast, the shutter closed on silence, every signal accounted for. For real hardware we estimate the aim error from published device latencies ([LASER.md](LASER.md), "Error budget from published hardware data").

- The guest runs under software emulation and stops as a whole when the Mac does not give QEMU a core: over 300 s idle the stall probe saw 115–1126 stops over 5 ms depending on what else the Mac was doing, the worst 78 ms; with all Mac cores busy, 626 in 60 s (`scripts/stall-host.sh`). A late URGENT or COMMAND is excused only when the stops on its way can cover how late it was; any other late signal fails the check.
- The guest sometimes stops as a whole under emulation; the checks then restart it and run the target again.
- A shutter closure in a kill run is excused for the whole time the run's fault is marked, from the kill of relay B until its restart is seen after the pattern, whether or not the kill caused it; late signals in that window are excused the same way.
- COMMAND still waits behind a BACKGROUND send already under way in a relay; only URGENT has its own forward thread.
- If the next node takes a signal and then never answers (stopped, not dead), the sending thread of source cannot be freed by its time limit. source still ends its run and gives up on the manifest; the process finishes exiting when that node dies.
- Sometimes a laser run fails on shutter closures during the pattern that no guest stop seen by the stall probe explains: 5 of 121 laser tries recorded since 2026-12-08 02:50, when the check began excusing guest stops: 1 of 4 calm runs on 2026-12-09 00:51, the first try and the first repeat of one drift run on 2026-12-09 22:38, and 2 of 24 runs on 2026-12-10 02:24 (both passed on their first repeat). In the first three tries every URGENT arrived in time; in the last two 5 of 995 and 6 of 1053 came late. The likely cause, not confirmed on such a run itself: a kernel trace of another run (LASER_TRACE=1) showed the guest pausing several times in a row for 2–5 ms, below the 5 ms threshold of the pause probe, so the probe could not excuse them. The sink now logs each URGENT's issue-to-arrival time (`sink: URGENT issued->arrived`).
- Tested only on macOS with QEMU. Linux, Windows (WSL2) and real boards are described in [PLATFORMS.md](PLATFORMS.md) and not tested. Times on real hardware are expected to be steadier, with pauses absent or far fewer than on a MacBook.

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
LASER.md         the laser procedure in detail: eye model, gate, checks, replays, history
QNX_EVIDENCE.md  what ran on QNX, with output
PLATFORMS.md     Linux, Windows (WSL2) and real boards; the guest address variables
```

## Sources

Clinical: fixation of the eye by a suction ring (femtosecond laser cataract surgery)

1. Nagy ZZ, Takacs AI, Filkorn T, Kránitz K, Gyenes A, Juhász É, Sándor GL, Kovacs I, Juhász T, Slade S. Complications of femtosecond laser-assisted cataract surgery. *J Cataract Refract Surg.* 2014;40(1):20–28. doi:[10.1016/j.jcrs.2013.08.046](https://doi.org/10.1016/j.jcrs.2013.08.046)
2. Chang JS, Chen IN, Chan WM, Ng JC, Chan VK, Law AK. Initial evaluation of a femtosecond laser system in cataract surgery. *J Cataract Refract Surg.* 2014;40(1):29–36. doi:[10.1016/j.jcrs.2013.08.045](https://doi.org/10.1016/j.jcrs.2013.08.045)
3. Abell RG, Darian-Smith E, Kan JB, Allen PL, Ewe SY, Vote BJ. Femtosecond laser-assisted cataract surgery versus standard phacoemulsification cataract surgery: outcomes and safety in more than 4000 cases at a single center. *J Cataract Refract Surg.* 2015;41(1):47–52. doi:[10.1016/j.jcrs.2014.06.025](https://doi.org/10.1016/j.jcrs.2014.06.025) (the 2.5% suction loss for this group as given in the summary table of *Review of Ophthalmology*)
4. Singh S, Sachdev MS, Kumar H, Dabas G, Hikkalagutti KS, Upadhyay A, Kumar R. Fluctuations in intraocular pressure before and after femtosecond laser pretreatment for cataract surgery. *Indian J Ophthalmol.* 2026;74(3):381–388. doi:[10.4103/ijo.ijo_1244_25](https://doi.org/10.4103/ijo.ijo_1244_25)

Blinks

5. Schuhmann L, Büchner T, Heinrich M, Volk GF, Denzler J, Guntinas-Lichius O. Automated analysis of spontaneous eye blinking in patients with acute facial palsy or facial synkinesis. *Sci Rep.* 2024;14(1):17726. doi:[10.1038/s41598-024-68707-x](https://doi.org/10.1038/s41598-024-68707-x)
6. Nakamura Y, Matsuda J, Suzuki K, Toyoda H, Hakamata N, Shimamoto T, Kinoshita S. Measurement of spontaneous blinks with a high-speed blink analyzing system [in Japanese, English abstract]. *Nippon Ganka Gakkai Zasshi.* 2008;112(12):1059–1067. PubMed [19157026](https://pubmed.ncbi.nlm.nih.gov/19157026/)
7. Bentivoglio AR, Bressman SB, Cassetta E, Carretta D, Tonali P, Albanese A. Analysis of blink rate patterns in normal subjects. *Mov Disord.* 1997;12(6):1028–1034. doi:[10.1002/mds.870120629](https://doi.org/10.1002/mds.870120629)

Hardware latencies (used in [LASER.md](LASER.md), "Error budget from published hardware data")

8. Teiwes W, Grecu H. Multidimensional eye tracking and position measurement system for diagnosis and treatment of the eye. US patent RE42998 E1, reissued 2011-12-06. [patents.google.com/patent/USRE42998E1](https://patents.google.com/patent/USRE42998E1/en)
9. Lee HM, De Guzman PP, Kardos VJ, Fu H. System and method for ophthalmic laser surgery employing eye tracking without eye docking. International patent application WO 2014/149774 A2, published 2014-09-25. [patents.google.com/patent/WO2014149774A2](https://patents.google.com/patent/WO2014149774A2/en)
10. Teiwes W, Grecu H. Method and apparatus for eye tracking latency reduction. European patent application EP 1602322 A1, published 2005-12-07. [patents.google.com/patent/EP1602322A1](https://patents.google.com/patent/EP1602322A1/en)
11. Novanta. 62xxK & 83xxK galvanometer scanners, specifications (small angle step response). Product page, read 2026-12-11. [novanta.com/precision-manufacturing/?p=1643](https://novanta.com/precision-manufacturing/?p=1643)

The eye

12. Drasdo N, Fowler CW. Non-linear projection of the retinal image in a wide-angle schematic eye. *Br J Ophthalmol.* 1974;58(8):709–714. doi:[10.1136/bjo.58.8.709](https://doi.org/10.1136/bjo.58.8.709)

## License

[Apache License 2.0](LICENSE). The `Dockerfile` in `docker-mac/` keeps its original maintainer label from BlackBerry QNX.
