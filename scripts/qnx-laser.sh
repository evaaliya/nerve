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
# The network runs under supervisor -L in every mode, so the modes
# differ only in the load and the kill. Quiet logs (SIGNAL_QUIET=1).
# The run fails when there is no "laser done", a pulse ran longer than
# the URGENT deadline after the eye moved, a spot was fired twice or
# while the eye moved, or the sink books are not "unaccounted 0".
# The pulse time after the move is checked twice: as the sink reports it
# when "eye moved" reaches it, and from the source's event time and the
# sink's pulse times (one guest clock), which also covers a move the
# sink never heard because a relay was dead. A silence must be closed by
# the shutter timer, not by the model step.
#   qnx-laser.sh calm|flood|kill|kill-move [run-number]
set -eu

# Prints "on -T TYPE" when a QNX security policy is in use, else nothing.
nerve_on() {
    if [ -e /dev/secpolgenerate ] || [ -e /proc/boot/secpol.bin ]; then
        echo "on -T $1"
    fi
}

mode=${1:-calm}
case "$mode" in
    calm | flood | kill | kill-move) ;;
    *)
        echo "laser: mode must be calm, flood, kill or kill-move" >&2
        exit 2
        ;;
esac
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

fail() {
    echo "laser: FAIL $1" >&2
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

if [ "$mode" = flood ]; then
    echo 'flood on' > /dev/signal-source
    echo "laser: flood on"
    # The flood fills the relay queues before the procedure starts.
    sleep 1
fi

# 100..1200 ms after the start (kill-move: 650..1200 ms), from two bytes
# of /dev/urandom.
r=$(od -An -N2 -tu2 /dev/urandom | tr -d ' ')
if [ "$mode" = kill-move ]; then
    eye_ms=$((650 + r % 551))
else
    eye_ms=$((100 + r % 1101))
fi
eye_pause=$(printf '%d.%03d' $((eye_ms / 1000)) $((eye_ms % 1000)))
echo "laser: eye moved planned $eye_ms ms after laser start"

killer=
kills=0
case "$mode" in kill | kill-move) kills=1 ;; esac
if [ "$kills" -eq 1 ]; then
    victim=$(node_pid relay-b)
    [ -n "$victim" ] || fail "relay-b has no pid in the supervisor log"
    (
        sleep 0.6
        "$LATE" fault-begin kill-relay-b
        kill -KILL "$victim"
        echo "laser: killed relay-b pid $victim 600 ms after laser start"
    ) &
    killer=$!
fi

echo 'laser start' > /dev/signal-source
echo "laser: laser start"
sleep "$eye_pause"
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
if [ "$kills" -eq 1 ]; then
    wait_line 50 '^supervisor: restarted relay-b' /tmp/supervisor.out || true
    "$LATE" fault-end kill-relay-b
fi
if [ "$mode" = flood ]; then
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
if [ "$mode" = kill-move ]; then
    [ "$silent" -ge 1 ]; check $? "the silence closed the shutter before the unheard move ($silent)"
fi
restarts=$(grep -c '^supervisor: restarted ' /tmp/supervisor.out || true)
if [ "$kills" -eq 1 ]; then
    [ "$restarts" -eq 1 ] && grep '^supervisor: restarted relay-b' /tmp/supervisor.out >/dev/null
    check $? "relay-b restarted once ($restarts restarts)"
else
    [ "$restarts" -eq 0 ]; check $? "no node restarted ($restarts restarts)"
fi

# One line for the table of runs.
awk -v mode="$mode" -v run="$run" -v eye="$eye_ms" -v after="$after_ms" -v failed="$failed" -v silent="$silent" '
    /^sink: laser done:/ { full = $6; cut = $8 }
    /^sink: laser / && /eye moved/ && /exposure after the move/ {
        for (i = 1; i <= NF; i++) if ($i == "move" && $(i + 2) == "ms") ex = $(i + 1)
    }
    /^sink: unaccounted / { un = $3 }
    /^sink: laser / && /no word from the eye tracker for / {
        for (i = 1; i <= NF; i++) if ($i == "for" && $(i + 2) == "ms") age = $(i + 1)
    }
    END {
        printf "laser-run: mode %s run %s full %s cut %s exposure_ms %s after_move_ms %s eye_ms %s silent %s silent_age_ms %s unaccounted %s result %s\n",
            mode, run, full == "" ? "none" : full, cut == "" ? "none" : cut,
            ex == "" ? "none" : ex, after, eye, silent, age == "" ? "none" : age,
            un == "" ? "none" : un, failed ? "FAIL" : "PASS"
    }' /tmp/sink.out

exit "$failed"
