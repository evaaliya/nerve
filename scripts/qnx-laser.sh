#!/bin/sh
# One retinal laser procedure on the live network, on the QNX guest.
# The arm goes home, then to the treatment pose (30 mm from the eye) and
# rests; "laser start" begins the 25-spot pattern. At a random moment
# 100-1200 ms after the start (from /dev/urandom) the eye tracker says
# "eye moved", and 300 ms later "eye steady". The sink prints a line
# per spot, the shutter closing, and "laser done" with the protocol.
#   flood: the BACKGROUND flood is on during the procedure.
#   kill:  relay B is killed 600 ms after the start; the supervisor
#          restarts it and the procedure goes on.
#   kill-move: as kill, but the eye moves 650-1200 ms after the start,
#          always while relay B is dead (the supervisor holds its
#          restart for 2 s), so the sink never hears the move and only
#          the silence closes the shutter.
#   shake: as calm, but the simulated eye shakes all the time from
#          "laser start": "eye shake <random seed>" adds an 80 Hz tremor
#          of 1 um, a 300 um/s drift that turns every 100-300 ms, and
#          microsaccades of 50-250 um in 15-30 ms about four times a
#          second; "eye moved" is a 1000 um saccade in a random direction
#          over 30 ms, and "eye steady" follows 300 ms later.
#   shake-flood: as shake, with the flood on.
#   shake-kill: the shake of shake and the kill of kill-move together:
#          the eye shakes from "laser start", relay B is killed 600 ms
#          after it and restarted 2 s later, and the 1000 um saccade comes
#          650-1200 ms after the start, while relay B is dead. After the
#          silence is closed by the shutter timer, no pulse may begin
#          before the first new eye sample, and the first 3 full pulses
#          after the restart must miss by at most 50 um.
#   shake-blink: as shake, and the eye blinks once: "eye shake <seed>
#          blink" lays out, from the same seed, a blink 300-1000 ms after
#          "laser start", 200-320 ms long. While the lid is down the eye
#          goes on moving, but its samples say "not visible". The sink
#          must close the gate when the first such sample arrives (within
#          the URGENT deadline of the blink's start), cut a pulse that was
#          on, begin no pulse until two visible samples came after the
#          blink, and the first 3 full pulses after the blink must miss by
#          at most 50 um.
# The network runs under supervisor -L in every mode, so the modes
# differ only in the load and the kill. Quiet logs (SIGNAL_QUIET=1).
# The run fails when there is no "laser done", the laser stayed allowed
# to fire longer than the URGENT deadline after the eye moved, a pulse
# ran longer than that after the move, a spot was fired twice or while
# the eye moved, or the sink books are not "unaccounted 0".
# The main check is the time the laser was allowed to fire (the gate
# open, also in the pause between pulses) between the move, as the
# source took it, and "eye steady" (300 ms later when the sink never
# heard the move). Pulse time alone can hide a slow signal in a pause.
# The shutter timer's closures are placed against "laser start", "laser
# done" and "stop". A close inside the pattern fails the run unless a
# guest stall on its way covers the silence or a fault of this run (relay
# B killed) was on, by the rule late signals get (qnx-late-check.sh
# closes); kill and kill-move must have at least one.
# The pulse time after the move is checked twice: as the sink reports it
# when "eye moved" reaches it, and from the source's event time and the
# sink's pulse times (one guest clock), which also covers a move the
# sink never heard because a relay was dead. A silence must be closed by
# the shutter timer, not by the model step.
# The aim: the scanner follows the eye through each pulse; the sink lists
# every aim update of each pulse ("sink: laser aim NN: T:X,Y ...") and the
# aim holds between updates. The true eye comes from the source's own
# model ("source: eye model" and, with the shake, every event of it),
# computed again here every 0.1 ms. The aim error of a full pulse is the
# largest distance between the aim and the eye over the pulse. It must
# be at most 50 um in the shake modes and 0 in the others, where the eye
# stays still. The error without tracking (the eye's own offset) is
# printed for comparison. moving_shots counts full pulses with at least
# 2 ms inside a saccade (the eye faster than 1000 um/s); in the shake
# modes each of them must also miss by at most 50 um, and its largest
# miss is printed on its own. A run has only about 5 microsaccades over
# the pattern, so at least 5 moving shots are asked of the whole series
# (make run-laser), not of one run. fast_closes counts the gate closing
# because the expected miss went over the aim limit.
# LASER_TRACE=1: the QNX kernel trace (tracelogger, wide events, ring
# mode, no kernel call events) is recorded from just before "laser start"
# until "laser done" into /tmp/laser-trace.kev, at most 20 MB and 25 s;
# read it with traceprinter. Without it the run is the same as before.
#   qnx-laser.sh calm|flood|kill|kill-move|shake|shake-flood|shake-kill|shake-blink [run-number]
set -eu

# Prints "on -T TYPE" when a QNX security policy is in use, else nothing.
nerve_on() {
    if [ -e /dev/secpolgenerate ] || [ -e /proc/boot/secpol.bin ]; then
        echo "on -T $1"
    fi
}

mode=${1:-calm}
case "$mode" in
    calm | flood | kill | kill-move | shake | shake-flood | shake-kill | shake-blink) ;;
    *)
        echo "laser: mode must be calm, flood, kill, kill-move, shake, shake-flood, shake-kill or shake-blink" >&2
        exit 2
        ;;
esac
flood=0
case "$mode" in flood | shake-flood) flood=1 ;; esac
shake=0
case "$mode" in shake | shake-flood | shake-kill | shake-blink) shake=1 ;; esac
# The eye blinks once (shake-blink).
blink=0
[ "$mode" = shake-blink ] && blink=1
# The eye moves while relay B is dead (kill-move, shake-kill).
dead_move=0
case "$mode" in kill-move | shake-kill) dead_move=1 ;; esac
run=${2:-1}
bindir=/tmp
LATE=/tmp/qnx-late-check.sh
for p in supervisor source relay sink; do
    [ -x "$bindir/$p" ] || { echo "laser: $bindir/$p is missing" >&2; exit 2; }
done

stop_all() {
    slay -Q -f supervisor >/dev/null 2>&1 || true
    slay -Q -f telemetry >/dev/null 2>&1 || true
    slay -Q -f source >/dev/null 2>&1 || true
    slay -Q -f relay >/dev/null 2>&1 || true
    slay -Q -f sink >/dev/null 2>&1 || true
}

dump() {
    echo "--- supervisor ---"
    cat /tmp/supervisor.out 2>/dev/null || true
    echo "--- source ---"
    cat /tmp/source.out 2>/dev/null || true
    echo "--- relay A ---"
    cat /tmp/relay-a.out 2>/dev/null || true
    echo "--- relay B ---"
    cat /tmp/relay-b.out 2>/dev/null || true
    echo "--- sink ---"
    cat /tmp/sink.out 2>/dev/null || true
}

# The kernel trace of this run (LASER_TRACE=1).
TRACE_FILE=/tmp/laser-trace.kev
trace=${LASER_TRACE:-0}
tracer=

trace_start() {
    [ "$trace" = 1 ] || return 0
    # Only one tracelogger at a time: a logger left by a cut-off run goes.
    slay -Q -f -s SIGINT tracelogger >/dev/null 2>&1 || true
    rm -f "$TRACE_FILE" /tmp/laser-trace.out
    # -w: wide events (a thread's priority with every state change).
    # -r: ring mode, the events stay in the kernel's buffers and the file
    # is written only when the logger stops, so the trace writes nothing
    # to the guest's disk during the procedure. -k 384: 384 buffers of
    # 16 KB per CPU hold the whole procedure. -F1: no kernel call events;
    # with them the kernel dropped the events of one CPU for 100 ms in a
    # trial run. Thread, message, pulse, timer and interrupt events stay.
    # -s 25: a stray logger stops by itself; -S 20M: the file stays under
    # 20 MB of /tmp.
    tracelogger -w -r -k 384 -F1 -s 25 -S 20M -f "$TRACE_FILE" > /tmp/laser-trace.out 2>&1 &
    tracer=$!
    # The logger needs a moment to attach to the kernel's trace buffers.
    sleep 0.3
    echo "laser: kernel trace on, tracelogger pid $tracer"
}

trace_stop() {
    [ -n "$tracer" ] || return 0
    # SIGINT: tracelogger writes what it holds and exits.
    kill -INT "$tracer" >/dev/null 2>&1 || true
    wait "$tracer" || true
    tracer=
    cat /tmp/laser-trace.out 2>/dev/null || true
    if [ -s "$TRACE_FILE" ]; then
        echo "laser: kernel trace $TRACE_FILE $(wc -c < "$TRACE_FILE" | tr -d ' ') bytes"
    else
        echo "laser: kernel trace missing or empty"
    fi
}

fail() {
    echo "laser: FAIL $1" >&2
    trace_stop
    stop_all
    dump
    exit 1
}

node_pid() {
    grep -E "^supervisor: (node|restarted) $1 pid=" /tmp/supervisor.out |
        tail -1 | sed 's/.*pid=//'
}

# Waits for a line matching $2 in file $3: $1 tries, 0.2 s apart.
wait_line() {
    w=0
    while [ "$w" -lt "$1" ]; do
        grep -E "$2" "$3" >/dev/null 2>&1 && return 0
        w=$((w + 1))
        sleep 0.2
    done
    return 1
}

echo "guest: $(uname -a)"
echo "laser: mode $mode run $run bindir $bindir"

stop_all
# qconn keeps TCP 8000, which telemetry needs, and ignores SIGTERM.
slay -Q -f -s SIGKILL qconn >/dev/null 2>&1 || true
rm -f /tmp/supervisor.out /tmp/source.out /tmp/sink.out /tmp/relay-a.out \
    /tmp/relay-b.out /tmp/telemetry.out

export SIGNAL_QUIET=1
"$LATE" start 120 || fail "the stall probe did not start"
$(nerve_on nerve_supervisor_t) "$bindir/supervisor" -k 3 -w 1500 -L > /tmp/supervisor.out 2>&1 &
sup=$!

i=0
while [ "$i" -lt 50 ] && [ ! -e /dev/signal-source ]; do
    i=$((i + 1))
    sleep 0.2
done
[ -e /dev/signal-source ] || fail "path missing"
wait_line 50 'sink: state NORMAL' /tmp/sink.out || fail "sink did not reach NORMAL"

echo 'arm home' > /dev/signal-source
echo 'arm treat' > /dev/signal-source
echo "laser: arm treat"
# The arm rests at the treatment pose: 10 s at most.
wait_line 50 '^sink: arm at the treatment pose' /tmp/sink.out ||
    fail "the arm did not come to rest at the treatment pose within 10 s"
grep '^sink: arm at the treatment pose' /tmp/sink.out | tail -1

if [ "$flood" -eq 1 ]; then
    echo 'flood on' > /dev/signal-source
    echo "laser: flood on"
    # The flood fills the relay queues before the procedure starts.
    sleep 1
fi

# Before the kill timer below, so the trace start does not shift the kill.
trace_start

# 100..1200 ms after the start (kill-move, shake-kill: 650..1200 ms), from
# two bytes of /dev/urandom.
r=$(od -An -N2 -tu2 /dev/urandom | tr -d ' ')
if [ "$dead_move" -eq 1 ]; then
    eye_ms=$((650 + r % 551))
else
    eye_ms=$((100 + r % 1101))
fi
eye_pause=$(printf '%d.%03d' $((eye_ms / 1000)) $((eye_ms % 1000)))
echo "laser: eye moved planned $eye_ms ms after laser start"

killer=
kills=0
case "$mode" in kill | kill-move | shake-kill) kills=1 ;; esac
if [ "$kills" -eq 1 ]; then
    victim=$(node_pid relay-b)
    [ -n "$victim" ] || fail "relay-b has no pid in the supervisor log"
    (
        sleep 0.6
        "$LATE" fault-begin kill-relay-b
        kill -KILL "$victim"
        echo "laser: killed relay-b pid $victim 600 ms after laser start"
        # The kill on the guest's CLOCK_MONOTONIC (the clock of the sink's
        # and the source's ns), read right after kill returns, in whole ms
        # (the probe's "now"): relay B was dead by the end of that ms.
        killed_ms=$("$bindir/stall-probe" now 2>/dev/null) || killed_ms=none
        echo "laser: killed relay-b at_ms $killed_ms"
    ) &
    killer=$!
fi

# The shake seed (0..4294967295) and the jump direction (0..359 degrees),
# from /dev/urandom.
if [ "$shake" -eq 1 ]; then
    seed=$(od -An -N4 -tu4 /dev/urandom | tr -d ' ')
    r=$(od -An -N2 -tu2 /dev/urandom | tr -d ' ')
    jump_deg=$((r % 360))
    jump=$(awk -v d="$jump_deg" 'BEGIN {
        a = d * 3.14159265358979323846 / 180
        x = 1000 * cos(a); y = 1000 * sin(a)
        printf "%d %d\n", (x < 0 ? x - 0.5 : x + 0.5), (y < 0 ? y - 0.5 : y + 0.5) }')
fi

echo 'laser start' > /dev/signal-source
echo "laser: laser start"
if [ "$blink" -eq 1 ]; then
    echo "eye shake $seed blink" > /dev/signal-source
    echo "laser: eye shake seed $seed with a blink"
elif [ "$shake" -eq 1 ]; then
    echo "eye shake $seed" > /dev/signal-source
    echo "laser: eye shake seed $seed"
fi
sleep "$eye_pause"
if [ "$shake" -eq 1 ]; then
    echo "eye jump $jump" > /dev/signal-source
    echo "laser: eye jump $jump um ($jump_deg degrees)"
fi
echo 'eye moved' > /dev/signal-source
echo "laser: eye moved"
sleep 0.3
echo 'eye steady' > /dev/signal-source
echo "laser: eye steady"

if [ -n "$killer" ]; then
    wait "$killer" || true
fi
# The procedure ends: 20 s at most.
done_ok=1
wait_line 100 '^sink: laser done' /tmp/sink.out || done_ok=0
trace_stop
if [ "$kills" -eq 1 ]; then
    wait_line 50 '^supervisor: restarted relay-b' /tmp/supervisor.out || true
    "$LATE" fault-end kill-relay-b
fi
if [ "$flood" -eq 1 ]; then
    echo 'flood off' > /dev/signal-source
fi
echo 'arm home' > /dev/signal-source
sleep 0.5
echo 'stop' > /dev/signal-source

i=0
while [ "$i" -lt 300 ] && kill -0 "$sup" >/dev/null 2>&1; do
    i=$((i + 1))
    sleep 0.2
done
if kill -0 "$sup" >/dev/null 2>&1; then
    echo "laser: supervisor still running 60 s after stop; stopping the network"
    stop_all
fi
set +e
wait "$sup"
sup_status=$?
set -e

dump
"$LATE" check late-check || true

echo "--- laser ---"
grep -E '^sink: (laser |arm at the treatment pose|state |unaccounted|shutter timer|no shutter timer)' /tmp/sink.out || true

# Each check prints ok or FAIL and the run goes on to the table line; with
# set -e the first failed test would end the script before check printed it.
set +e
failed=0
check() {
    if [ "$1" -eq 0 ]; then
        echo "laser: ok   $2"
    else
        echo "laser: FAIL $2"
        failed=1
    fi
}

[ "$sup_status" -eq 0 ]; check $? "supervisor exit 0"
[ "$done_ok" -eq 1 ]; check $? "laser done within 20 s"
# Every exposure line carries its own limit, the URGENT deadline.
over=$(awk '
    /^sink: laser / && /exposure after (the|a) move/ {
        for (i = 1; i <= NF; i++) {
            if ($i == "move" && $(i + 2) == "ms") e = $(i + 1) + 0
            if ($i == "(limit") l = $(i + 1) + 0
        }
        if (e > l) n++
    }
    END { print n + 0 }' /tmp/sink.out)
[ "$over" -eq 0 ]; check $? "no exposure after the move above the URGENT deadline ($over lines)"
# Pulse time in the 300 ms after the source took "eye moved", whatever
# the sink heard. "eye steady" comes 300 ms or more after the move.
ev_ns=$(sed -n 's/^source: person-in event_ns \([0-9]*\) .*/\1/p' /tmp/source.out | head -1)
after=$(awk -v ev="${ev_ns:-0}" '
    /^sink: laser pulses limit_ns / {
        lim = $5
        for (i = 6; i <= NF; i++) {
            split($i, a, ":"); split(a[2], b, "-")
            lo = b[1] + 0; hi = b[2] + 0
            if (lo < ev) lo = ev
            if (hi > ev + 300000000) hi = ev + 300000000
            if (hi > lo) sum += hi - lo
        }
        found = 1
    }
    END {
        if (!found || ev == 0) { print "none none"; exit }
        printf "%.1f %d\n", sum / 1e6, (sum > lim) ? 1 : 0
    }' /tmp/sink.out)
after_ms=${after% *}
after_over=${after#* }
echo "laser: eye moved at source event_ns ${ev_ns:-none}; pulse time in the 300 ms after it ${after_ms} ms"
[ "$after_over" = 0 ]; check $? "pulse time after the move within the URGENT deadline, from the source's clock (${after_ms} ms)"
grep '^sink: laser done: .* none twice' /tmp/sink.out >/dev/null; check $? "no spot fired twice"
grep '^sink: laser done: .* none while the eye moved' /tmp/sink.out >/dev/null
check $? "no spot fired while the eye moved"
grep '^sink: unaccounted 0$' /tmp/sink.out >/dev/null; check $? "sink: unaccounted 0"
grep '^sink: shutter timer at priority' /tmp/sink.out >/dev/null; check $? "the shutter timer started"
by_step=$(grep -c '^sink: laser .*no word from the eye tracker.*closed by the model step' /tmp/sink.out || true)
[ "$by_step" -eq 0 ]; check $? "every silence closed by the shutter timer, none by the model step ($by_step)"
silent=$(grep -c '^sink: laser .*no word from the eye tracker for .*closed by the shutter timer' /tmp/sink.out || true)
# The silence closes the shutter before the URGENT deadline is over.
late=$(awk '
    /^sink: laser / && /no word from the eye tracker for / {
        for (i = 1; i <= NF; i++) {
            if ($i == "for" && $(i + 2) == "ms") a = $(i + 1) + 0
            if ($i == "(limit") l = $(i + 1) + 0
        }
        if (a > l) n++
    }
    END { print n + 0 }' /tmp/sink.out)
[ "$late" -eq 0 ]; check $? "every silence closed the shutter within the URGENT deadline ($late lines over)"
if [ "$dead_move" -eq 1 ]; then
    [ "$silent" -ge 1 ]; check $? "the silence closed the shutter before the unheard move ($silent)"
fi
# The time the laser was allowed to fire after the move, from the
# source's event times and the sink's allowed intervals (one guest clock).
steady_ns=$(awk -v ev="${ev_ns:-0}" '
    /^source: person-out event_ns / && $4 + 0 > ev + 0 && s == "" { s = $4 }
    END { print s }' /tmp/source.out)
stop_ns=$(sed -n 's/^source: stop at_ns \([0-9]*\)$/\1/p' /tmp/source.out | head -1)
heard=0
grep '^sink: laser eye moved: URGENT' /tmp/sink.out >/dev/null && heard=1
[ -n "$ev_ns" ] && [ -n "$steady_ns" ]
check $? "the source told when the eye moved and when it was steady (${ev_ns:-none}, ${steady_ns:-none})"
allowed=$(awk -v ev="${ev_ns:-0}" -v steady="${steady_ns:-0}" -v heard="$heard" '
    /^sink: laser allowed limit_ns / {
        lim = $5
        found = 1
        end = steady + (heard ? 0 : 300000000)
        for (i = 6; i <= NF; i++) {
            if ($i == "overflow") { of = 1; continue }
            split($i, a, ":"); split(a[2], b, "-")
            lo = b[1] + 0; hi = b[2] + 0
            if (lo < ev) lo = ev
            if (hi > end) hi = end
            if (hi > lo) sum += hi - lo
        }
    }
    END {
        if (!found || ev == 0 || steady == 0) { print "none 1 " of + 0; exit }
        printf "%.1f %d %d\n", sum / 1e6, (sum > lim) ? 1 : 0, of + 0
    }' /tmp/sink.out)
allowed_ms=${allowed%% *}
allowed_over=$(echo "$allowed" | awk '{ print $2 }')
allowed_of=$(echo "$allowed" | awk '{ print $3 }')
if [ "$heard" -eq 1 ]; then
    window="to eye steady"
else
    window="to 300 ms after eye steady, the sink never heard the move"
fi
echo "laser: laser allowed to fire after the move ${allowed_ms} ms (window from the move ${window})"
[ "$allowed_of" = 0 ]; check $? "every allowed interval kept (no overflow)"
[ "$allowed_over" = 0 ]; check $? "laser allowed after the move within the URGENT deadline (${allowed_ms} ms)"
delay_ms=$(awk '
    /^sink: laser eye moved: URGENT / {
        for (i = 1; i <= NF; i++) if ($i ~ /arrived$/) d = $(i + 1)
    }
    END { print (d == "" ? "none" : d) }' /tmp/sink.out)

# Each closure by the shutter timer against the laser pattern and stop.
# The spot is the one the pattern was at; age is how old the newest
# URGENT was. "last URGENT" means the stream had ended: no URGENT came after.
closures=$(awk -v stop="${stop_ns:-0}" '
    /^sink: laser pulses limit_ns / {
        for (i = 6; i <= NF; i++) {
            split($i, a, ":"); split(a[2], b, "-")
            np++; pspot[np] = a[1] + 0; pstart[np] = b[1] + 0
        }
    }
    /^sink: shutter timer closes / {
        start = $6; done = $8; last = $10
        for (i = 11; i <= NF; i++) {
            if ($i == "overflow") continue
            split($i, a, ":"); split(a[2], b, "/")
            nc++; at[nc] = b[1] + 0; iss[nc] = b[2] + 0
        }
    }
    END {
        for (k = 1; k <= nc; k++) {
            if (start == 0 || at[k] < start) where = "before"
            else if (done == 0 || at[k] <= done) where = "during"
            else where = "after"
            spot = 1
            for (j = 1; j <= np; j++) if (pstart[j] < at[k] && pspot[j] + 1 > spot) spot = pspot[j] + 1
            printf "laser: shutter closure %d %s the laser pattern, spot %02d, newest URGENT %.1f ms old, %s ms after laser done, %s ms after stop, for the last URGENT %s\n",
                k, where, spot, (at[k] - iss[k]) / 1e6,
                (done == 0 ? "none" : sprintf("%.1f", (at[k] - done) / 1e6)),
                (stop == 0 ? "none" : sprintf("%.1f", (at[k] - stop) / 1e6)),
                (iss[k] == last ? "yes" : "no")
        }
    }' /tmp/sink.out)
[ -n "$closures" ] && echo "$closures"
silent_during=$(sed -n 's/^sink: shutter timer: .*silent_during \([0-9]*\),.*/\1/p' /tmp/sink.out | head -1)
silent_after=$(sed -n 's/^sink: shutter timer: .*silent_after \([0-9]*\)).*/\1/p' /tmp/sink.out | head -1)
# Every close during the pattern is held against the stall probe and the
# faults of this run by the rule late signals get (qnx-late-check.sh).
"$LATE" closes laser-closes /tmp/sink.out > /tmp/laser-closes.out 2>&1
closes_rc=$?
cat /tmp/laser-closes.out
silent_unexcused=$(sed -n 's/^laser-closes: silence closes during the laser pattern .*, outside \([0-9]*\)$/\1/p' /tmp/laser-closes.out)
[ "$closes_rc" -eq 0 ]
check $? "every silence close during the laser pattern inside a guest stall or a fault of this run (${silent_during:-none} during, ${silent_unexcused:-none} outside)"
case "$mode" in
    kill | kill-move | shake-kill)
        [ "${silent_during:-0}" -ge 1 ]
        check $? "the silence closed the shutter during the laser pattern (${silent_during:-none})"
        ;;
esac
# shake-kill: the first close by the shutter timer during the pattern (the
# silence), and the first pulse after it. That pulse must aim from an eye
# sample issued after the silence's newest URGENT, and begin after it
# arrived; no pulse begins between the close and that sample.
resume_ns=
if [ "$mode" = shake-kill ]; then
    resume=$(awk '
        /^sink: laser pulses limit_ns / {
            for (i = 6; i <= NF; i++) {
                split($i, a, ":"); split(a[2], b, "-")
                np++; pst[np] = b[1] + 0
            }
        }
        /^sink: shutter timer closes / {
            start = $6; done = $8
            for (i = 11; i <= NF; i++) {
                if ($i == "overflow") continue
                split($i, a, ":"); split(a[2], b, "/")
                if (c == "" && start > 0 && b[1] + 0 >= start && (done == 0 || b[1] + 0 <= done)) {
                    c = b[1] + 0; ci = b[2] + 0
                }
            }
        }
        /^sink: laser first pulse after the hold: / {
            nr++; rat[nr] = $11 + 0; ris[nr] = $16 + 0; rar[nr] = $18 + 0
        }
        END {
            if (c == "") { print "none none none none none"; exit }
            for (k = 1; k <= nr; k++) if (rat[k] > c) { p = rat[k]; e = ris[k]; ea = rar[k]; break }
            if (p == "") { print c, ci, "none none none"; exit }
            n = 0
            for (j = 1; j <= np; j++) if (pst[j] > c && pst[j] < ea) n++
            print c, ci, p, e, ea, n
        }' /tmp/sink.out)
    echo "laser: silence close and the first pulse after it (close_ns, newest URGENT issued_ns, pulse_ns, eye sample issued_ns, arrived_ns, pulses between): $resume"
    set -- $resume
    if [ "$#" -eq 6 ]; then
        resume_ns=$3
        awk -v c="$1" -v ci="$2" -v p="$3" -v e="$4" -v a="$5" -v n="$6" \
            'BEGIN { exit !(e + 0 > ci + 0 && a + 0 > c + 0 && p + 0 >= a + 0 && n + 0 == 0) }'
        check $? "no pulse between the silence close and the first new eye sample; the first pulse after it aims from a new sample ($(awk -v p="$3" -v a="$5" 'BEGIN { printf "%.1f", (p - a) / 1e6 }') ms after it arrived)"
    else
        false
        check $? "a silence close during the pattern and a pulse after it ($resume)"
    fi
fi
# shake-blink: the blink as the source laid it out, against the sink's
# gate and pulses (one guest clock). The sink learns of the blink from the
# first sample that says "not visible", so a pulse may begin between the
# blink's start and that sample's arrival; it must then be cut when the
# sample arrives (a pulse that ended whole before it is not cut, but
# counted as on at the blink). From that arrival until two visible samples came after
# the blink (the second is issued at least 2 ms after its end) no pulse
# may begin and the laser may not be allowed to fire.
if [ "$blink" -eq 1 ]; then
    bline=$(grep '^source: eye model blink start_ns ' /tmp/source.out | tail -1)
    [ -n "$bline" ]; check $? "the source told its blink"
    blink_start=$(echo "$bline" | awk '{ print $6 }')
    blink_len=$(echo "$bline" | awk '{ print $8 }')
    blink_end=$((${blink_start:-0} + ${blink_len:-0}))
    nclose=$(grep -c '^sink: laser blink closed_ns ' /tmp/sink.out || true)
    [ "$nclose" -eq 1 ]; check $? "the sink closed the gate for the blink once ($nclose)"
    bres=$(awk -v bs="${blink_start:-0}" -v be="$blink_end" -v sample=2000000 '
        /^sink: laser blink closed_ns / { if (c == "") c = $5 + 0 }
        /^sink: laser pulses limit_ns / {
            lim = $5
            for (i = 6; i <= NF; i++) {
                split($i, a, ":"); split(a[2], b, "-")
                np++; ps[np] = b[1] + 0; pe[np] = b[2] + 0
            }
        }
        /^sink: laser allowed limit_ns / {
            for (i = 6; i <= NF; i++) {
                if ($i == "overflow") continue
                split($i, a, ":"); split(a[2], b, "-")
                na++; as[na] = b[1] + 0; ae[na] = b[2] + 0
            }
        }
        END {
            if (c == "" || bs == 0) { print "none"; exit }
            hold = be + sample
            for (j = 1; j <= np; j++) {
                if (ps[j] >= c && ps[j] < hold) bad++
                # A pulse on when the blink began may not run past the close.
                if (ps[j] < c && pe[j] > bs) { on++; if (pe[j] > c) uncut++ }
            }
            for (j = 1; j <= na; j++) {
                lo = as[j] > c ? as[j] : c; hi = ae[j] < hold ? ae[j] : hold
                if (hi > lo) allowed += hi - lo
            }
            printf "%.1f %d %d %d %.1f %.1f %s\n", (c - bs) / 1e6, bad + 0, on + 0, uncut + 0, allowed / 1e6, lim / 1e6, c
        }' /tmp/sink.out)
    echo "laser: blink at source start_ns ${blink_start:-none} for $(awk -v l="${blink_len:-0}" 'BEGIN { printf "%.1f", l / 1e6 }') ms; sink (gate close after the start ms, pulses begun while not visible, pulses on at the start, of them not cut, allowed ms while not visible, limit ms, close_ns): $bres"
    set -- $bres
    if [ "$#" -eq 7 ]; then
        awk -v d="$1" -v l="$6" 'BEGIN { exit !(d + 0 >= 0 && d + 0 <= l + 0) }'
        check $? "the gate closed $1 ms after the blink began (limit $6 ms)"
        [ "$2" -eq 0 ] && awk -v a="$5" 'BEGIN { exit !(a + 0 == 0) }'
        check $? "no pulse began and the laser was not allowed while the eye was not visible ($2 pulses, $5 ms allowed)"
        # The result first: the if below would overwrite $?.
        [ "$4" -eq 0 ]
        past=$?
        if [ "$3" -eq 0 ]; then
            check "$past" "no pulse was on when the blink began, nothing to cut"
        else
            check "$past" "no pulse on at the blink ran past the moment the sink learned of it ($3 on, $4 ran past)"
        fi
    else
        false
        check $? "the sink closed the gate for the blink ($bres)"
    fi
    grep '^sink: laser done: .* none while the eye was not visible' /tmp/sink.out >/dev/null
    check $? "no spot fired while the eye was not visible (sink protocol)"
    # The aim of the first 3 full pulses after the blink (below).
    resume_ns=$blink_end
fi
# The aim against the source's eye model, for every full pulse: the aim
# holds its last update, the eye is computed again every 0.1 ms with the
# formulas of the source (src/common/eye_model.c).
grep '^source: eye model drift_um_s ' /tmp/source.out >/dev/null
check $? "the source told its eye model"
if [ "$shake" -eq 1 ]; then
    grep '^source: eye model shake seed ' /tmp/source.out >/dev/null
    check $? "the source told its shake"
fi
grep '^sink: laser aim updates not kept 0 (at most [0-9]* per spot), lost from the receive thread 0$' \
    /tmp/sink.out >/dev/null
check $? "every aim update kept ($(sed -n 's/^sink: laser aim updates not kept \([0-9]*\) .*lost from the receive thread \([0-9]*\)$/\1 not kept, \2 lost/p' /tmp/sink.out))"
! grep '^sink: laser aim line of spot .* did not fit' /tmp/sink.out >/dev/null
check $? "every aim line printed"
aim=$(awk -v rs="${resume_ns:-0}" '
    function sdone(s, d) { if (s <= 0) return 0; if (s >= d) return 1; return (1 - cos(PI * s / d)) / 2 }
    function srate(s, d) { if (s <= 0 || s >= d) return 0; return PI / (2 * d / 1e9) * sin(PI * s / d) }
    # Sets EX, EY (um) and EV (um/s): the eye at t.
    function eye(t,    a, f, r, mv, tt, tau, sec, k, vx, vy) {
        EX = 0; EY = 0; EV = 0
        if (!model || t <= t0) return
        a = ang
        EX = v * (t - t0) / 1e9 * cos(a); EY = v * (t - t0) / 1e9 * sin(a)
        vx = v * cos(a); vy = v * sin(a)
        if (tj >= 0) {
            f = sdone(t - tj, jn); r = srate(t - tj, jn)
            EX += f * jdx; EY += f * jdy; vx += r * jdx; vy += r * jdy
        }
        if (shake && t > ts && nt > 0) {
            mv = (te < 0 || t < te); tt = mv ? t : te
            tau = tt - ts; sec = tau / 1e9
            EX += ta * (sin(W * sec + px) - sin(px)); EY += ta * (sin(W * sec + py) - sin(py))
            if (mv) { vx += ta * W * cos(W * sec + px); vy += ta * W * cos(W * sec + py) }
            k = 1
            while (k < nt && tT[k + 1] <= tau) k++
            EX += tX[k] + tVX[k] * (tau - tT[k]) / 1e9; EY += tY[k] + tVY[k] * (tau - tT[k]) / 1e9
            if (mv) { vx += tVX[k]; vy += tVY[k] }
            for (k = 1; k <= nm && mT[k] < tau; k++) {
                f = sdone(tau - mT[k], mD[k]); r = srate(tau - mT[k], mD[k])
                EX += f * mDX[k]; EY += f * mDY[k]
                if (mv) { vx += r * mDX[k]; vy += r * mDY[k] }
            }
        }
        EV = sqrt(vx * vx + vy * vy)
    }
    BEGIN { PI = 3.14159265358979323846 }
    /^source: eye model drift_um_s / {
        v = $5 + 0; ang = ($7 + 0) * PI / 180; t0 = $9 + 0
        jdx = $11 + 0; jdy = $12 + 0; tj = $14 + 0; jn = $16 + 0; model = 1
    }
    /^source: eye model shake seed / {
        shake = 1; ts = $8 + 0; te = $10 + 0; W = 2 * PI * ($12 + 0); ta = $14 + 0
        px = $16 + 0; py = $18 + 0
    }
    /^source: eye shake turn / {
        nt++; tT[nt] = $6 + 0; tX[nt] = $7 + 0; tY[nt] = $8 + 0; tVX[nt] = $9 + 0; tVY[nt] = $10 + 0
    }
    /^source: eye shake micro / {
        nm++; mT[nm] = $6 + 0; mD[nm] = $7 + 0; mDX[nm] = $8 + 0; mDY[nm] = $9 + 0
    }
    /^sink: laser pulses limit_ns / {
        for (i = 6; i <= NF; i++) {
            split($i, p, ":"); split(p[2], b, "-")
            ps[p[1] + 0] = b[1] + 0; pe[p[1] + 0] = b[2] + 0
        }
    }
    /^sink: laser aim [0-9][0-9]: / {
        n = $4 + 0
        for (i = 5; i <= NF; i++) {
            split($i, p, ":"); split(p[2], c, ",")
            na[n]++; at[n, na[n]] = p[1] + 0; ax[n, na[n]] = c[1] + 0; ay[n, na[n]] = c[2] + 0
        }
        found = 1
    }
    END {
        if (!found || !model) { print "none none 0 0 0 none none 0"; exit }
        for (n = 1; n <= 25; n++) {
            if (!(n in ps) || pe[n] - ps[n] < 20000000) continue
            full++
            k = 0; fast = 0; total = 0; pw = 0
            for (t = ps[n]; t <= pe[n]; t += 100000) {
                while (k < na[n] && at[n, k + 1] <= t) k++
                total++
                eye(t)
                if (EV > 1000) fast++
                u = sqrt(EX * EX + EY * EY)
                if (u > un) un = u
                if (k == 0) { noaim++; continue }
                d = sqrt((ax[n, k] - EX) ^ 2 + (ay[n, k] - EY) ^ 2)
                if (d > pw) pw = d
            }
            if (pw > err) err = pw
            # 20 samples 0.1 ms apart: at least 2 ms inside a saccade.
            if (fast >= 20) { moving++; if (pw > merr) merr = pw }
            # The first 3 full pulses from the first pulse after the silence
            # (shake-blink: after the blink).
            if (rs > 0 && ps[n] >= rs && after < 3) { after++; if (pw > aerr) aerr = pw }
        }
        printf "%.1f %.1f %d %d %d %s %s %d\n", err, un, full, moving, noaim, (moving ? sprintf("%.1f", merr) : "none"), (after ? sprintf("%.1f", aerr) : "none"), after
    }' /tmp/source.out /tmp/sink.out)
aim_err=$(echo "$aim" | awk '{ print $1 }')
untracked=$(echo "$aim" | awk '{ print $2 }')
aim_full=$(echo "$aim" | awk '{ print $3 }')
moving_shots=$(echo "$aim" | awk '{ print $4 }')
no_aim=$(echo "$aim" | awk '{ print $5 }')
moving_err=$(echo "$aim" | awk '{ print $6 }')
after_err=$(echo "$aim" | awk '{ print $7 }')
after_n=$(echo "$aim" | awk '{ print $8 }')
if [ "$shake" -eq 1 ]; then aim_limit=50; else aim_limit=0; fi
echo "laser: aim error max ${aim_err} um (limit ${aim_limit})"
echo "laser: aim error without tracking max ${untracked} um"
echo "laser: moving shots ${moving_shots} (full pulses with at least 2 ms of the eye over 1000 um/s), aim error max over them ${moving_err} um"
[ "${no_aim:-1}" -eq 0 ]; check $? "every moment of every full pulse had an aim (${no_aim:-none} samples without)"
[ "$aim_err" != none ] && [ "${aim_full:-0}" -gt 0 ] &&
    awk -v e="$aim_err" -v l="$aim_limit" 'BEGIN { exit !(e + 0 <= l + 0) }'
check $? "aim error of every full pulse within ${aim_limit} um (${aim_err} um over ${aim_full:-0} full pulses)"
if [ "$shake" -eq 1 ]; then
    { [ "${moving_err:-none}" = none ] && [ "${moving_shots:-0}" -eq 0 ]; } ||
        awk -v e="${moving_err:-none}" 'BEGIN { exit !(e != "none" && e + 0 <= 50) }'
    check $? "every moving shot within 50 um (max ${moving_err:-none} um over ${moving_shots:-none})"
fi
if [ "$mode" = shake-blink ]; then
    echo "laser: after the blink, first 3 shots off by max ${after_err:-none} um"
    [ "${after_n:-0}" -eq 3 ] && awk -v e="${after_err:-none}" 'BEGIN { exit !(e != "none" && e + 0 <= 50) }'
    check $? "the first 3 full pulses after the blink within 50 um (max ${after_err:-none} um over ${after_n:-0})"
fi
if [ "$mode" = shake-kill ]; then
    echo "laser: after the restart, first 3 shots off by max ${after_err:-none} um"
    [ "${after_n:-0}" -eq 3 ] && awk -v e="${after_err:-none}" 'BEGIN { exit !(e != "none" && e + 0 <= 50) }'
    check $? "the first 3 full pulses after the restart within 50 um (max ${after_err:-none} um over ${after_n:-0})"
fi
fast_closes=$(grep -c '^sink: laser .*: eye moving fast, ' /tmp/sink.out || true)
echo "laser: fast eye closes ${fast_closes}"
eye_sample_ms=$(sed -n 's/^source: eye samples every \([0-9.]*\) ms while.*/\1/p' /tmp/source.out | head -1)

restarts=$(grep -c '^supervisor: restarted ' /tmp/supervisor.out || true)
if [ "$kills" -eq 1 ]; then
    [ "$restarts" -eq 1 ] && grep '^supervisor: restarted relay-b' /tmp/supervisor.out >/dev/null
    check $? "relay-b restarted once ($restarts restarts)"
else
    [ "$restarts" -eq 0 ]; check $? "no node restarted ($restarts restarts)"
fi

# One line for the table of runs.
awk -v mode="$mode" -v run="$run" -v eye="$eye_ms" -v allowed="$allowed_ms" -v delay="$delay_ms" -v sd="${silent_during:-none}" -v sa="${silent_after:-none}" -v su="${silent_unexcused:-none}" -v ae="${aim_err:-none}" -v ut="${untracked:-none}" -v fc="${fast_closes:-0}" -v ms="${moving_shots:-none}" -v me="${moving_err:-none}" -v es="${eye_sample_ms:-none}" -v failed="$failed" '
    /^sink: laser done:/ { full = $6; cut = $8 }
    /^sink: laser / && /eye moved/ && /exposure after the move/ {
        for (i = 1; i <= NF; i++) if ($i == "move" && $(i + 2) == "ms") ex = $(i + 1)
    }
    /^sink: unaccounted / { un = $3 }
    END {
        printf "laser-run: mode %s run %s full %s cut %s exposure_ms %s allowed_after_ms %s urgent_delay_ms %s silent_during %s silent_unexcused %s silent_after %s unaccounted %s eye_ms %s moving_shots %s moving_err_um %s aim_err_um %s untracked_um %s fast_closes %s eye_sample_ms %s result %s\n",
            mode, run, full == "" ? "none" : full, cut == "" ? "none" : cut,
            ex == "" ? "none" : ex, allowed, delay, sd, su, sa,
            un == "" ? "none" : un, eye, ms, me, ae, ut, fc, es, failed ? "FAIL" : "PASS"
    }' /tmp/sink.out

exit "$failed"
