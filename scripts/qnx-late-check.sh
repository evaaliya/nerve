#!/bin/sh
# Runs on the QNX guest. One place for the rule every guest check uses on
# late URGENT and COMMAND signals:
#
#   qnx-late-check.sh start [SECONDS]   start stall-probe beside the check
#   qnx-late-check.sh fault-begin NAME  the check is about to cause a fault
#   qnx-late-check.sh fault-end NAME    the fault the check caused is over
#   qnx-late-check.sh check LABEL [SINK_LOG...]
#                                       stop the probe and hold each late
#                                       URGENT or COMMAND against it
#   qnx-late-check.sh closes LABEL [SINK_LOG]
#                                       after check: hold each close of
#                                       the laser shutter timer during the
#                                       pattern against the same rule
#
# A late signal was on its way from (arrival - total) to arrival. It is
# inside a fault when that window meets a fault the check caused on
# purpose (SIGSTOP of a relay, a kill). Otherwise it meets a guest stall
# when its way meets a stall the probe saw ([due, due + late]); the
# probe slept one period before that wake-up, so the stop may have begun
# up to one period earlier ([due - period, due + late]). It is excused
# only if that most stall time on its way covers how late it was
# (a stall that merely touches its way is not enough); its line gives
# the stall time seen and the most possible.
# A late signal neither in a fault nor covered by stalls is a failure
# of the check: exit 1. No probe output is exit 2: then nothing can be
# told apart.
#
# A close of the laser shutter timer is held the same way: it waited on
# the way from the issue of the newest URGENT to the close, and it is
# excused when that way meets a fault of the check, or when the stall
# time on it covers how much longer than one URGENT period (20 ms) the
# silence lasted. Any other close during the laser pattern is a failure.
#
# The probe, the sink, and the fault marks all print CLOCK_MONOTONIC ms.
set -u

# The probe's stalls and the check's faults, and the stall time on a way
# [a, t] in ms: stalled, the time the probe saw; most, the same with
# each stall widened by the probe period before it (the probe slept one
# period before the late wake-up), time shared by two widened stalls
# counted once; hit, the first stall that meets the way, 0 when none.
COMMON_AWK='
function cover(a, t,    i, lo, hi, e0, last) {
    stalled = 0; most = 0; last = -1; hit = 0
    if (period <= 0) period = 10
    if (a < p0) return
    for (i = 1; i <= n; i++) {
        if (s0[i] <= t && s1[i] >= a) {
            if (!hit) hit = i
            lo = s0[i] > a ? s0[i] : a; hi = s1[i] < t ? s1[i] : t
            stalled += hi - lo
        }
        e0 = s0[i] - period
        if (last >= 0 && e0 < last) e0 = last
        lo = e0 > a ? e0 : a; hi = s1[i] < t ? s1[i] : t
        if (hi > lo) most += hi - lo
        if (s1[i] > last) last = s1[i]
    }
}
# The first fault of the check that meets the way [a, t], 0 when none.
function in_fault(a, t,    i, e) {
    for (i = 1; i <= nf; i++) {
        e = f1[i] < 0 ? t + 1 : f1[i]
        if (f0[i] <= t && e >= a) return i
    }
    return 0
}
FILENAME == probe && $2 == "start" { p0 = $3; period = $6 + 0; next }
FILENAME == probe && $2 == "woke" {
    n++; s0[n] = $7; s1[n] = $7 + $3 / 1000000
    if ($3 > worst) worst = $3
    next
}
FILENAME == probe { next }
FILENAME == faults && $1 == "begin" { nf++; fname[nf] = $2; f0[nf] = $3; f1[nf] = -1; next }
FILENAME == faults && $1 == "end" {
    for (i = nf; i >= 1; i--) if (fname[i] == $2 && f1[i] < 0) { f1[i] = $3; break }
    next
}
FILENAME == faults { next }
'

# Prints "on -T TYPE" when a QNX security policy is in use, else nothing.
nerve_on() {
    if [ -e /dev/secpolgenerate ] || [ -e /proc/boot/secpol.bin ]; then
        echo "on -T $1"
    fi
}

# LATE_CHECK_DIR lets the host tests run the same rule on fixtures.
DIR=${LATE_CHECK_DIR:-/tmp}
PROBE=${STALL_PROBE:-/tmp/stall-probe}
PROBE_OUT=$DIR/stall-probe.out
PROBE_PID=$DIR/stall-probe.pid
FAULTS=$DIR/late-faults.txt
# Wake-ups later than this are printed by the probe.
THRESHOLD_MS=5

stop_probe() {
    if [ -s "$PROBE_PID" ]; then
        pid=$(cat "$PROBE_PID")
        kill "$pid" >/dev/null 2>&1 || true
        i=0
        while [ "$i" -lt 20 ] && kill -0 "$pid" >/dev/null 2>&1; do
            i=$((i + 1))
            sleep 0.1
        done
    fi
    rm -f "$PROBE_PID"
}

cmd=${1:-}
case "$cmd" in
start)
    seconds=${2:-900}
    # A probe left over from a check that failed early would run on.
    stop_probe
    slay -Q -f stall-probe >/dev/null 2>&1 || true
    rm -f "$PROBE_OUT" "$FAULTS"
    : > "$FAULTS"
    if [ ! -x "$PROBE" ]; then
        echo "late-check: no stall probe at $PROBE; late signals cannot be checked" >&2
        exit 1
    fi
    $(nerve_on nerve_stall_probe_t) "$PROBE" "$seconds" "$THRESHOLD_MS" > "$PROBE_OUT" 2>&1 &
    echo "$!" > "$PROBE_PID"
    i=0
    while [ "$i" -lt 30 ]; do
        grep '^stall-probe: start ' "$PROBE_OUT" >/dev/null 2>&1 && exit 0
        i=$((i + 1))
        sleep 0.1
    done
    echo "late-check: the stall probe did not start" >&2
    cat "$PROBE_OUT" >&2 2>/dev/null || true
    exit 1
    ;;
fault-begin|fault-end)
    name=${2:-}
    [ -n "$name" ] || { echo "usage: qnx-late-check.sh $cmd NAME" >&2; exit 2; }
    now=$("$PROBE" now) || exit 1
    echo "${cmd#fault-} $name $now" >> "$FAULTS"
    exit 0
    ;;
check)
    label=${2:-}
    [ -n "$label" ] || { echo "usage: qnx-late-check.sh check LABEL [SINK_LOG...]" >&2; exit 2; }
    shift 2
    [ "$#" -gt 0 ] || set -- "$DIR/sink.out"
    stop_probe
    if ! grep '^stall-probe: start ' "$PROBE_OUT" >/dev/null 2>&1; then
        echo "$label: FAIL no stall probe output; late signals cannot be checked"
        exit 2
    fi
    [ -f "$FAULTS" ] || : > "$FAULTS"
    awk -v label="$label" -v probe="$PROBE_OUT" -v faults="$FAULTS" "$COMMON_AWK"'
        # sink: late signal N class C at T ms, total X ns
        $1 == "sink:" && $2 == "late" && $3 == "signal" && ($6 == "URGENT" || $6 == "COMMAND") {
            num = $4; c = $6; t = $8; total = $11
            a = t - total / 1000000
            late[c]++
            f = in_fault(a, t)
            if (f) {
                fault[c]++
                printf "%s: late %s %s inside the fault %s of this check (on its way %d ms to %d ms)\n", label, c, num, fname[f], a, t
                next
            }
            cover(a, t)
            if (hit) {
                # Class deadlines (signal_msg.h): URGENT 31 ms, COMMAND 62 ms.
                over = total / 1000000 - (c == "URGENT" ? 31 : 62)
                if (most + 0.05 >= over) {
                    stall[c]++
                    if (stalled >= over) covered++
                    printf "%s: late %s %s inside a guest stall of %.0f ms at %d ms (on its way %d ms to %d ms; %.1f ms over the deadline, %.1f ms of stalls on its way, at most %.1f ms)\n", label, c, num, s1[hit] - s0[hit], s0[hit], a, t, over, stalled, most
                    next
                }
                out[c]++
                printf "%s: FAIL late %s %s meets a guest stall of %.0f ms at %d ms, but the stalls on its way (%.1f ms seen, at most %.1f ms) do not cover how late it was (%.1f ms over the deadline; on its way %d ms to %d ms, total %d ns)\n", label, c, num, s1[hit] - s0[hit], s0[hit], stalled, most, over, a, t, total
                next
            }
            out[c]++
            why = a < p0 ? "; it left before the probe started" : ""
            printf "%s: FAIL late %s %s NOT inside a guest stall or a fault of this check (on its way %d ms to %d ms, total %d ns%s)\n", label, c, num, a, t, total, why
        }
        END {
            printf "%s: stall probe from %d ms, stalls over 5 ms %d, worst %d ns\n", label, p0, n, worst
            for (k = 1; k <= 2; k++) {
                c = k == 1 ? "URGENT" : "COMMAND"
                printf "%s: late %s %d: inside guest stalls %d, inside faults %d, outside %d\n", label, c, late[c], stall[c], fault[c], out[c]
            }
            si = stall["URGENT"] + stall["COMMAND"]; fi = fault["URGENT"] + fault["COMMAND"]
            printf "%s: late inside guest stalls whose stall time seen covers the lateness %d of %d (the rest are covered only with the probe period)\n", label, covered, si
            oi = out["URGENT"] + out["COMMAND"]
            printf "%s: late URGENT or COMMAND inside guest stalls %d, inside faults %d, outside %d\n", label, si, fi, oi
            exit oi > 0 ? 1 : 0
        }
    ' "$PROBE_OUT" "$FAULTS" "$@"
    exit $?
    ;;
closes)
    label=${2:-}
    [ -n "$label" ] || { echo "usage: qnx-late-check.sh closes LABEL [SINK_LOG]" >&2; exit 2; }
    sink_log=${3:-$DIR/sink.out}
    if ! grep '^stall-probe: start ' "$PROBE_OUT" >/dev/null 2>&1; then
        echo "$label: FAIL no stall probe output; shutter closes cannot be checked"
        exit 2
    fi
    if ! grep '^sink: shutter timer closes ' "$sink_log" >/dev/null 2>&1; then
        echo "$label: FAIL no shutter timer closes line in $sink_log"
        exit 2
    fi
    [ -f "$FAULTS" ] || : > "$FAULTS"
    awk -v label="$label" -v probe="$PROBE_OUT" -v faults="$FAULTS" "$COMMON_AWK"'
        # sink: shutter timer closes laser_start_ns S laser_done_ns D
        #   last_urgent_issued_ns L N:AT/ISSUED ... (ns)
        $1 == "sink:" && $2 == "shutter" && $3 == "timer" && $4 == "closes" && !seen {
            seen = 1
            start = $6 / 1000000; done = $8 / 1000000
            for (k = 11; k <= NF; k++) {
                if ($k == "overflow") { overflow = 1; continue }
                split($k, x, ":"); split(x[2], y, "/")
                num = x[1]; t = y[1] / 1000000; a = y[2] / 1000000
                if (start == 0 || t < start || (done != 0 && t > done)) continue
                during++
                f = in_fault(a, t)
                if (f) {
                    infault++
                    printf "%s: silence close %s inside the fault %s of this check (on its way %d ms to %d ms)\n", label, num, fname[f], a, t
                    continue
                }
                # URGENT period (source_ctl.h): one URGENT every 20 ms.
                over = t - a - 20
                cover(a, t)
                if (hit && most + 0.05 >= over) {
                    install++
                    printf "%s: silence close %s inside a guest stall of %.0f ms at %d ms (on its way %d ms to %d ms; %.1f ms past one URGENT period, %.1f ms of stalls on its way, at most %.1f ms)\n", label, num, s1[hit] - s0[hit], s0[hit], a, t, over, stalled, most
                    continue
                }
                out++
                if (hit)
                    printf "%s: FAIL silence close %s meets a guest stall of %.0f ms at %d ms, but the stalls on its way (%.1f ms seen, at most %.1f ms) do not cover the silence (%.1f ms past one URGENT period; on its way %d ms to %d ms)\n", label, num, s1[hit] - s0[hit], s0[hit], stalled, most, over, a, t
                else
                    printf "%s: FAIL silence close %s NOT inside a guest stall or a fault of this check (%.1f ms past one URGENT period; on its way %d ms to %d ms)\n", label, num, over, a, t
            }
        }
        END {
            if (overflow) {
                out++
                printf "%s: FAIL the sink kept only part of the shutter closes (overflow)\n", label
            }
            printf "%s: silence closes during the laser pattern %d: inside guest stalls %d, inside faults %d, outside %d\n", label, during, install, infault, out
            exit out > 0 ? 1 : 0
        }
    ' "$PROBE_OUT" "$FAULTS" "$sink_log"
    exit $?
    ;;
*)
    echo "usage: qnx-late-check.sh start [SECONDS] | fault-begin NAME | fault-end NAME | check LABEL [SINK_LOG...] | closes LABEL [SINK_LOG]" >&2
    exit 2
    ;;
esac
