#!/bin/bash
# The qnx-build container has a Python environment at this path; a Linux
# host or WSL2 may not, so it is activated only when present.
[ -f /usr/local/qnx/env/bin/activate ] && source /usr/local/qnx/env/bin/activate
# QNX_SDP is the SDP 8.0 install directory (default ~/qnx800).
QNX_SDP="${QNX_SDP:-$HOME/qnx800}"
source "$QNX_SDP/qnxsdp-env.sh"
set -eu

cd "$(dirname "$0")"
mkdir -p build

CFLAGS=(-std=c11 -Wall -Wextra -Werror -I src/common)

SINK_SRC=(src/sink/sink.c src/common/signal_msg.c src/common/net_state.c
    src/common/signal_ledger.c src/common/issued_log.c
    src/common/telemetry_snap.c src/common/telemetry_pub.c
    src/common/latency_stats.c src/common/node_store.c
    src/common/arm_model.c src/common/arm_drive.c src/common/arm_plan.c
    src/common/laser_proc.c src/common/eye_track.c -lsocket -lm -lsecpol)
SOURCE_SRC=(src/source/source.c src/common/signal_msg.c src/common/issue_order.c
    src/common/issued_log.c src/common/source_ctl.c src/common/eye_model.c
    src/common/net_state.c src/common/telemetry_snap.c
    src/common/telemetry_pub.c src/common/latency_stats.c
    src/common/close_list.c src/common/live_book.c src/common/node_store.c
    src/common/arm_model.c src/common/arm_plan.c -lsocket -lm -lsecpol)
RELAY_SRC=(src/relay/relay.c src/common/signal_msg.c src/common/signal_queue.c
    src/common/close_list.c src/common/drop_book.c src/common/node_store.c
    src/common/drop_notes.c -lsecpol)

ntoaarch64-gcc "${CFLAGS[@]}" -o build/sink "${SINK_SRC[@]}"
ntoaarch64-gcc "${CFLAGS[@]}" -o build/source "${SOURCE_SRC[@]}"
ntoaarch64-gcc "${CFLAGS[@]}" -o build/relay "${RELAY_SRC[@]}"
ntoaarch64-gcc "${CFLAGS[@]}" -o build/supervisor \
    src/supervisor/supervisor.c src/common/restart_limit.c \
    src/common/node_fault.c src/common/issued_log.c \
    src/common/signal_msg.c src/common/net_state.c \
    src/common/telemetry_snap.c src/common/telemetry_pub.c \
    src/common/latency_stats.c -lsocket -lsecpol
ntoaarch64-gcc "${CFLAGS[@]}" -o build/telemetry \
    src/telemetry/telemetry.c src/common/telemetry_snap.c \
    src/common/latency_stats.c src/common/net_state.c \
    src/common/signal_msg.c -lsocket -lsecpol
ntoaarch64-gcc "${CFLAGS[@]}" -o build/stall-probe src/stall-probe/stall_probe.c
# Test tool: a next node that takes one URGENT and never answers, for
# make run-hold-urgent.
ntoaarch64-gcc "${CFLAGS[@]}" -o build/hold-next tests/qnx/hold_next.c
