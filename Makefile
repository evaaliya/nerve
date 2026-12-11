#
# Host make orchestrates the QNX tools (inside the qnx-build container,
# or directly with QNX_BUILD=native) and the tests that run on the host.
#

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
# The container mounts the Mac home directory at /home/$(USER).
PROJECT_DIR := $(patsubst $(HOME)/%,/home/$(USER)/%,$(ROOT))

# Guest address. The defaults reach the QEMU guest on this Mac through
# the forwarded port; for another guest or a board set them on the command
# line, e.g. make upload QNX_SSH_HOST=<address> QNX_SSH_PORT=22. The port,
# user and key use the same names and defaults as the QEMU guide scripts.
QNX_SSH_HOST ?= localhost
QNX_SSH_PORT ?= 2222
QNX_SSH_USER ?= root
QNX_SSH_KEY  ?= $(HOME)/.ssh/id_ed25519
# docker: build inside the qnx-build container (macOS); native: run
# build.sh directly on a Linux host or WSL2 with the SDP installed.
QNX_BUILD    ?= docker
export QNX_SSH_HOST QNX_SSH_PORT QNX_SSH_USER QNX_SSH_KEY
SSH := ssh -p $(QNX_SSH_PORT) -i $(QNX_SSH_KEY) -o BatchMode=yes
SCP := scp -P $(QNX_SSH_PORT) -i $(QNX_SSH_KEY) -o BatchMode=yes
GUEST := $(QNX_SSH_USER)@$(QNX_SSH_HOST)

ifeq ($(QNX_BUILD),docker)
BUILD_CMD = docker exec qnx-build "$(PROJECT_DIR)/build.sh"
else ifeq ($(QNX_BUILD),native)
BUILD_CMD = ./build.sh
else
BUILD_CMD = $(error QNX_BUILD must be docker or native (got '$(QNX_BUILD)'))
endif

# A bare `make` builds the QNX programs (target `default`), not the first
# rule in this file.
.DEFAULT_GOAL := default

.PHONY: default all clean upload run test scenarios run-kill run-lock run-stop run-source run-flood run-dev run-telemetry run-long-flood run-long-live run-live-restart run-flood-hang run-hold-urgent panel-check measure stall-check run-arm-stop run-laser arm-telemetry-check replay-venv replay-rrd replay-view laser-replay-a-rrd laser-replay-a-view laser-replay-b-rrd laser-replay-b-view laser-replay-c-rrd laser-replay-c-view laser-replay-c-view-retina laser-replay-c-view-spots laser-replay-d-rrd laser-replay-d-view laser-replay-d-view-retina laser-replay-d-view-spots laser-replay-e-rrd laser-replay-e-view laser-replay-e-view-retina laser-replay-e-view-spots

build/latency-report: src/latency-report/latency_report.c \
		src/common/latency_stats.c src/common/latency_stats.h
	mkdir -p build
	cc -std=c11 -Wall -Wextra -Werror -DLATENCY_STATS_CAP=32768 -I src/common -o $@ \
		src/latency-report/latency_report.c src/common/latency_stats.c

CHAIN_URGENT := 3
CHAIN_COMMAND := 3
CHAIN_BACKGROUND := 3
FLOOD_URGENT := 3
FLOOD_COMMAND := 3
FLOOD_BACKGROUND := 40
FLOOD_QUEUE := 8
# 34 calm runs and 34 flood runs: 3 URGENT each, so the 99th percentile
# has at least 100 samples (102). A non-zero guest status or a log
# without "sink: unaccounted 0" stops the target. That run is kept.
MEASURE_N ?= 34
# Each measure run is killed after this many seconds, so a hung guest
# cannot stall the target; a run takes ~10 s.
MEASURE_LIMIT_S ?= 180
# Shell words put before each measure run on the guest, e.g.
# MEASURE_ENV="export SIGNAL_ARM=0;" to measure without the arm model.
MEASURE_ENV ?=
# Calm runs with the sink free, then the same number pinned to CPU 0: the
# experiment that made pinning the sink the default.
STALL_K ?= 20
# Each make measure and make stall-check keeps its logs in its own
# directory; build/<check>/latest points at the newest. Nothing is erased.
RUN_STAMP := $(shell date +%Y%m%d-%H%M%S)
MEASURE_DIR := build/measure/runs/$(RUN_STAMP)
STALL_DIR := build/stall/runs/$(RUN_STAMP)
# Arm stop series: ARM_N calm runs, then ARM_N under the flood.
# One "person in" per run; each run has its own time limit (ARM_LIMIT_S).
ARM_N ?= 34
ARM_LIMIT_S ?= 120
ARM_DIR := build/arm/runs/$(RUN_STAMP)
# Laser series: LASER_N runs in each of LASER_MODES.
LASER_N ?= 1
LASER_LIMIT_S ?= 120
LASER_MODES ?= calm flood kill kill-move shake shake-flood shake-kill shake-blink
LASER_DIR := build/laser/runs/$(RUN_STAMP)
# LASER_TRACE=1: each laser run records the QNX kernel trace of the
# procedure on the guest and the run folder gets it as <mode>-NN.kev.
LASER_TRACE ?=
LASER_TRACE_ENV := $(if $(filter 1,$(LASER_TRACE)),LASER_TRACE=1 ,)

default:
	mkdir -p build
	$(BUILD_CMD)

all: default

test: build/latency-report
	mkdir -p build
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-deadline \
		tests/test_deadline.c src/common/signal_msg.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-queue \
		tests/test_queue.c src/common/signal_queue.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-net-state \
		tests/test_net_state.c src/common/net_state.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-restart \
		tests/test_restart.c src/common/restart_limit.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-ledger \
		tests/test_ledger.c src/common/signal_ledger.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-close-list \
		tests/test_close_list.c src/common/close_list.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-latency-stats \
		tests/test_latency_stats.c src/common/latency_stats.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-issue-order \
		tests/test_issue_order.c src/common/issue_order.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-fault \
		tests/test_fault.c src/common/node_fault.c src/common/issued_log.c \
		src/common/restart_limit.c src/common/signal_msg.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-source-ctl \
		tests/test_source_ctl.c src/common/source_ctl.c src/common/arm_model.c \
		src/common/eye_model.c -lm
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-telemetry \
		tests/test_telemetry.c src/common/telemetry_snap.c \
		src/common/latency_stats.c src/common/net_state.c \
		src/common/signal_msg.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-books \
		tests/test_books.c src/common/live_book.c src/common/close_list.c \
		src/common/signal_ledger.c src/common/drop_book.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-node-store \
		tests/test_node_store.c src/common/node_store.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-drop-notes \
		tests/test_drop_notes.c src/common/drop_notes.c
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-arm \
		tests/test_arm.c src/common/arm_model.c src/common/arm_drive.c \
		src/common/arm_plan.c src/common/eye_track.c -lm
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-laser \
		tests/test_laser.c src/common/laser_proc.c src/common/arm_model.c \
		src/common/arm_drive.c src/common/eye_track.c -lm
	mkdir -p build/replay
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/replay/arm-replay-pose \
		scripts/arm-replay-pose.c src/common/arm_model.c -lm
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-eye \
		tests/test_eye.c src/common/eye_model.c src/common/eye_track.c -lm
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o build/test-sched \
		tests/test_sched.c
	./build/test-deadline
	./build/test-queue
	./build/test-net-state
	./build/test-restart
	./build/test-ledger
	./build/test-close-list
	./build/test-latency-stats
	./build/test-issue-order
	./build/test-fault
	./build/test-source-ctl
	./build/test-telemetry
	./build/test-books
	./build/test-node-store
	./build/test-drop-notes
	./build/test-arm
	./build/test-laser
	./build/test-eye
	./build/test-sched
	sh tests/test_late_check.sh
	bash tests/test_series_watchdog.sh
	bash tests/test_guest_address.sh
	bash tests/test_laser_trace.sh
	/usr/bin/ruby tests/test_panel.rb
	/usr/bin/ruby tests/test_arm_report.rb
	/usr/bin/python3 tests/test_replay.py
	/usr/bin/python3 tests/test_laser_replay.py
	LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 /usr/bin/ruby tests/test_scenario_report.rb
	./build/latency-report tests/fixtures/sink-latency-a.txt \
		tests/fixtures/sink-latency-b.txt > build/sink-latency.out
	diff -u tests/fixtures/sink-latency.expected build/sink-latency.out
	./build/latency-report tests/fixtures/order-stall.txt \
		tests/fixtures/order-clean.txt tests/fixtures/order-edge.txt \
		tests/fixtures/order-ahead.txt > build/order-latency.out
	diff -u tests/fixtures/order-latency.expected build/order-latency.out
	./build/latency-report --stalls tests/fixtures/order-stall.txt \
		tests/fixtures/order-clean.txt tests/fixtures/order-edge.txt \
		tests/fixtures/order-ahead.txt > build/order-stalls.out
	diff -u tests/fixtures/order-stalls.expected build/order-stalls.out

clean:
	rm -rf build

upload: default
	$(SSH) $(GUEST) "slay -Q -f supervisor >/dev/null 2>&1 || true; slay -Q -f telemetry >/dev/null 2>&1 || true; slay -Q -f sink >/dev/null 2>&1 || true; slay -Q -f relay >/dev/null 2>&1 || true; slay -Q -f source >/dev/null 2>&1 || true"
	$(SSH) $(GUEST) "slay -Q -f stall-probe >/dev/null 2>&1 || true"
	$(SCP) ./build/source ./build/sink ./build/relay ./build/supervisor ./build/telemetry ./build/stall-probe $(GUEST):/tmp/
	$(SCP) ./scripts/qnx-scenario.sh ./scripts/qnx-late-check.sh $(GUEST):/tmp/
	$(SSH) $(GUEST) "chmod +x /tmp/stall-probe /tmp/qnx-late-check.sh /tmp/qnx-scenario.sh"

run: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh calm $(CHAIN_URGENT) $(CHAIN_COMMAND) $(CHAIN_BACKGROUND)'

run-flood: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh flood $(FLOOD_URGENT) $(FLOOD_COMMAND) $(FLOOD_BACKGROUND) $(FLOOD_QUEUE)'

run-kill: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/supervisor /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh kill'

run-lock: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/supervisor /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh lock'

run-stop: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/supervisor /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh stop'

run-source: upload
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/supervisor /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh source'

run-dev: upload
	$(SCP) ./scripts/qnx-dev.sh $(GUEST):/tmp/qnx-dev.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-dev.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-dev.sh'

run-long-flood: upload
	$(SCP) ./scripts/qnx-long-flood.sh $(GUEST):/tmp/qnx-long-flood.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-long-flood.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-long-flood.sh 60'

run-long-live: upload
	$(SCP) ./scripts/qnx-long-live.sh $(GUEST):/tmp/qnx-long-live.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-long-live.sh /tmp/stall-probe /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-long-live.sh 600'

# The live network under supervisor with node kills; restarted nodes go
# on from the books of the killed ones.
RESTART_S ?= 300
RESTART_PLAN ?= all
run-live-restart: upload
	$(SCP) ./scripts/qnx-live-restart.sh $(GUEST):/tmp/qnx-live-restart.sh
	bash scripts/live-restart-check.sh $(RESTART_S) $(RESTART_PLAN)

run-flood-hang: upload
	$(SCP) ./scripts/qnx-flood-hang.sh $(GUEST):/tmp/qnx-flood-hang.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-flood-hang.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-flood-hang.sh urgent && /tmp/qnx-flood-hang.sh mute'

# source must end its run when the next node takes an URGENT and never
# answers, which the send time limit cannot free.
run-hold-urgent: upload
	$(SCP) ./build/hold-next ./scripts/qnx-hold-urgent.sh $(GUEST):/tmp/
	$(SSH) $(GUEST) 'chmod +x /tmp/hold-next /tmp/qnx-hold-urgent.sh /tmp/source; /tmp/qnx-hold-urgent.sh'

panel-check: upload
	bash scripts/panel-check.sh

scenarios: upload build/latency-report
	bash scripts/run-scenarios.sh

run-telemetry: upload
	$(SCP) ./scripts/qnx-telemetry.sh $(GUEST):/tmp/qnx-telemetry.sh
	./scripts/host-telemetry.py

measure: upload build/latency-report
	mkdir -p $(MEASURE_DIR)
	ln -sfn runs/$(RUN_STAMP) build/measure/latest
	echo "measure: logs in $(MEASURE_DIR)"
	case '$(MEASURE_N)' in \
	  ''|*[!0-9]*|0) echo "measure: MEASURE_N must be a positive integer" >&2; exit 2 ;; \
	esac
	n='$(MEASURE_N)'; \
	i=1; \
	while [ "$$i" -le "$$n" ]; do \
	  log=$$(printf '$(MEASURE_DIR)/calm-%02d.log' "$$i"); \
	  set +e; \
	  bash scripts/watchdog.sh $(MEASURE_LIMIT_S) calm-$$i $(MEASURE_DIR) $(SSH) $(GUEST) "$(MEASURE_ENV) chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh calm $(CHAIN_URGENT) $(CHAIN_COMMAND) $(CHAIN_BACKGROUND) $$i" > "$$log"; \
	  status=$$?; \
	  set -e; \
	  if [ "$$status" -ne 0 ]; then \
	    echo "measure: calm $$i exited $$status" >&2; \
	    exit "$$status"; \
	  fi; \
	  if ! grep -q 'sink: unaccounted 0' "$$log"; then \
	    echo "measure: calm $$i has no unaccounted 0" >&2; \
	    exit 1; \
	  fi; \
	  i=$$((i + 1)); \
	done; \
	i=1; \
	while [ "$$i" -le "$$n" ]; do \
	  log=$$(printf '$(MEASURE_DIR)/flood-%02d.log' "$$i"); \
	  set +e; \
	  bash scripts/watchdog.sh $(MEASURE_LIMIT_S) flood-$$i $(MEASURE_DIR) $(SSH) $(GUEST) "$(MEASURE_ENV) chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh flood $(FLOOD_URGENT) $(FLOOD_COMMAND) $(FLOOD_BACKGROUND) $(FLOOD_QUEUE) $$i" > "$$log"; \
	  status=$$?; \
	  set -e; \
	  if [ "$$status" -ne 0 ]; then \
	    echo "measure: flood $$i exited $$status" >&2; \
	    exit "$$status"; \
	  fi; \
	  if ! grep -q 'sink: unaccounted 0' "$$log"; then \
	    echo "measure: flood $$i has no unaccounted 0" >&2; \
	    exit 1; \
	  fi; \
	  i=$$((i + 1)); \
	done; \
	set -e; \
	echo "=== calm ==="; \
	./build/latency-report $(MEASURE_DIR)/calm-*.log; \
	echo "=== flood ==="; \
	./build/latency-report $(MEASURE_DIR)/flood-*.log; \
	echo "=== late URGENT and COMMAND: inside guest stalls, inside faults or outside ==="; \
	grep -h -E '^late-check: late (URGENT|COMMAND) [0-9]+ inside' $(MEASURE_DIR)/calm-*.log $(MEASURE_DIR)/flood-*.log || true; \
	awk '/^late-check: late URGENT or COMMAND inside/ { s += $$9; f += $$12; o += $$14; n++ } END { printf "measure: late URGENT or COMMAND in %d runs: inside guest stalls %d, inside faults %d, outside %d\n", n, s, f, o }' $(MEASURE_DIR)/calm-*.log $(MEASURE_DIR)/flood-*.log

stall-check: upload build/latency-report
	mkdir -p $(STALL_DIR)
	ln -sfn runs/$(RUN_STAMP) build/stall/latest
	echo "stall-check: logs in $(STALL_DIR)"
	case '$(STALL_K)' in \
	  ''|*[!0-9]*|0) echo "stall-check: STALL_K must be a positive integer" >&2; exit 2 ;; \
	esac
	k='$(STALL_K)'; \
	i=1; \
	while [ "$$i" -le "$$k" ]; do \
	  log=$$(printf '$(STALL_DIR)/free-%02d.log' "$$i"); \
	  set +e; \
	  $(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh calm $(CHAIN_URGENT) $(CHAIN_COMMAND) $(CHAIN_BACKGROUND)' > "$$log"; \
	  status=$$?; \
	  set -e; \
	  if [ "$$status" -ne 0 ]; then \
	    echo "stall-check: free $$i exited $$status" >&2; \
	    exit "$$status"; \
	  fi; \
	  if ! grep -q 'sink: unaccounted 0' "$$log"; then \
	    echo "stall-check: free $$i has no unaccounted 0" >&2; \
	    exit 1; \
	  fi; \
	  i=$$((i + 1)); \
	done; \
	i=1; \
	while [ "$$i" -le "$$k" ]; do \
	  log=$$(printf '$(STALL_DIR)/pinned-%02d.log' "$$i"); \
	  set +e; \
	  $(SSH) $(GUEST) 'chmod +x /tmp/qnx-scenario.sh /tmp/source /tmp/sink /tmp/relay; /tmp/qnx-scenario.sh calm $(CHAIN_URGENT) $(CHAIN_COMMAND) $(CHAIN_BACKGROUND) pin' > "$$log"; \
	  status=$$?; \
	  set -e; \
	  if [ "$$status" -ne 0 ]; then \
	    echo "stall-check: pinned $$i exited $$status" >&2; \
	    exit "$$status"; \
	  fi; \
	  if ! grep -q 'sink: unaccounted 0' "$$log"; then \
	    echo "stall-check: pinned $$i has no unaccounted 0" >&2; \
	    exit 1; \
	  fi; \
	  i=$$((i + 1)); \
	done; \
	set -e; \
	echo "=== free ==="; \
	./build/latency-report --stalls $(STALL_DIR)/free-*.log; \
	echo "=== pinned ==="; \
	./build/latency-report --stalls $(STALL_DIR)/pinned-*.log

# The arm stops for "person in": delay from the event to
# the brake, reaction path, braking path, stopped before the eye. Logs
# of every run in build/arm/runs/<time>/; build/arm/latest points there.
run-arm-stop: upload
	mkdir -p $(ARM_DIR)
	ln -sfn runs/$(RUN_STAMP) build/arm/latest
	echo "run-arm-stop: logs in $(ARM_DIR)"
	case '$(ARM_N)' in \
	  ''|*[!0-9]*|0) echo "run-arm-stop: ARM_N must be a positive integer" >&2; exit 2 ;; \
	esac
	$(SCP) ./scripts/qnx-arm-stop.sh $(GUEST):/tmp/qnx-arm-stop.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-arm-stop.sh'
	n='$(ARM_N)'; \
	for mode in calm flood; do \
	  i=1; \
	  while [ "$$i" -le "$$n" ]; do \
	    log=$$(printf '$(ARM_DIR)/%s-%02d.log' "$$mode" "$$i"); \
	    set +e; \
	    bash scripts/watchdog.sh $(ARM_LIMIT_S) $$mode-$$i $(ARM_DIR) $(SSH) $(GUEST) "/tmp/qnx-arm-stop.sh $$mode $$i" > "$$log" 2>&1; \
	    status=$$?; \
	    set -e; \
	    if [ "$$status" -ne 0 ]; then \
	      echo "run-arm-stop: $$mode $$i exited $$status" >&2; \
	      exit "$$status"; \
	    fi; \
	    i=$$((i + 1)); \
	  done; \
	done
	/usr/bin/ruby scripts/arm_report.rb $(ARM_DIR)/calm-*.log $(ARM_DIR)/flood-*.log | tee $(ARM_DIR)/report.txt

# The retinal laser procedure: the arm holds the head at the treatment
# pose, the sink fires 25 spots, and "eye moved" closes the shutter.
# LASER_N runs in each of LASER_MODES: calm, flood, kill (relay B killed),
# kill-move (the eye moves while relay B is dead), shake and shake-flood
# (the eye shakes all the time; the aim follows it through every pulse),
# shake-kill (the eye shakes, relay B dies mid-procedure and the eye makes
# a saccade while it is dead), shake-blink (the eye shakes and blinks once;
# the laser holds while the eye is not visible).
# Logs in
# build/laser/runs/<time>/; build/laser/latest points there.
run-laser: upload
	mkdir -p $(LASER_DIR)
	ln -sfn runs/$(RUN_STAMP) build/laser/latest
	echo "run-laser: logs in $(LASER_DIR)"
	case '$(LASER_N)' in \
	  ''|*[!0-9]*|0) echo "run-laser: LASER_N must be a positive integer" >&2; exit 2 ;; \
	esac
	$(SCP) ./scripts/qnx-laser.sh $(GUEST):/tmp/qnx-laser.sh
	$(SSH) $(GUEST) 'chmod +x /tmp/qnx-laser.sh'
	n='$(LASER_N)'; \
	for mode in $(LASER_MODES); do \
	  i=1; \
	  while [ "$$i" -le "$$n" ]; do \
	    log=$$(printf '$(LASER_DIR)/%s-%02d.log' "$$mode" "$$i"); \
	    set +e; \
	    bash scripts/watchdog.sh $(LASER_LIMIT_S) $$mode-$$i $(LASER_DIR) $(SSH) $(GUEST) "$(LASER_TRACE_ENV)/tmp/qnx-laser.sh $$mode $$i" > "$$log" 2>&1; \
	    status=$$?; \
	    set -e;$(if $(LASER_TRACE_ENV), kev=$$(printf '$(LASER_DIR)/%s-%02d.kev' "$$mode" "$$i"); $(SCP) $(GUEST):/tmp/laser-trace.kev "$$kev" || echo "run-laser: no kernel trace for $$mode $$i" >&2;) \
	    grep -h '^laser-run: ' "$$log" || true; \
	    if [ "$$status" -ne 0 ]; then \
	      echo "run-laser: $$mode $$i exited $$status" >&2; \
	      exit "$$status"; \
	    fi; \
	    i=$$((i + 1)); \
	  done; \
	done
	grep -h '^laser-run: ' $(LASER_DIR)/*.log | tee $(LASER_DIR)/table.txt
	@# A run has only about 5 microsaccades over its pattern, so the
	@# moving shots are asked of the series: at least 5 over all shake runs.
	@awk '$$3 == "shake" || $$3 == "shake-flood" || $$3 == "shake-kill" || $$3 == "shake-blink" { n++; for (i = 1; i < NF; i++) if ($$i == "moving_shots") sum += $$(i + 1) } \
	  END { if (!n) exit 0; \
	        printf "run-laser: moving shots over %d shake runs %d (need at least 5)\n", n, sum; \
	        if (sum < 5) { print "run-laser: FAIL the series fired fewer than 5 full pulses while the eye moved"; exit 1 } }' \
	  $(LASER_DIR)/table.txt > $(LASER_DIR)/series.txt; \
	  status=$$?; cat $(LASER_DIR)/series.txt; cat $(LASER_DIR)/series.txt >> $(LASER_DIR)/table.txt; exit $$status

# Telemetry gives the arm to a client that sends "arm".
arm-telemetry-check: upload
	python3 scripts/arm-telemetry-check.py

# Replay of one real arm stop run in Rerun. rerun-sdk is pinned in
# scripts/replay-requirements.txt and lives in a venv under build/
# (Python >= 3.11; nothing is installed globally). Wheels already fetched
# into build/replay/wheels are used without the network.
# Playback 0.02 (50x slower), set in the blueprint stored in the file.
REPLAY_PY ?= /opt/homebrew/bin/python3.13
REPLAY_VENV := build/replay/venv
REPLAY_RRD := build/replay/ours-flood-11.rrd
REPLAY_WHEELS := $(if $(wildcard build/replay/wheels/*.whl),--no-index --find-links build/replay/wheels)

$(REPLAY_VENV)/bin/rerun: scripts/replay-requirements.txt
	mkdir -p build/replay
	test -x $(REPLAY_VENV)/bin/python || $(REPLAY_PY) -m venv $(REPLAY_VENV)
	$(REPLAY_VENV)/bin/python -m pip install --disable-pip-version-check \
		$(REPLAY_WHEELS) -r scripts/replay-requirements.txt
	touch $@

replay-venv: $(REPLAY_VENV)/bin/rerun

build/replay/arm-replay-pose: scripts/arm-replay-pose.c src/common/arm_model.c src/common/arm_model.h
	mkdir -p build/replay
	cc -std=c11 -Wall -Wextra -Werror -I src/common -o $@ \
		scripts/arm-replay-pose.c src/common/arm_model.c -lm

# Writes build/replay/ours-flood-11.rrd from replay/kept-run/; fails if the
# model and a journal differ by more than 0.01 mm in any frame. Then reads
# the file back and checks the gap label of every frame against the journal.
replay-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/replay_rrd.py --runs replay/kept-run \
		--pose build/replay/arm-replay-pose --out $(REPLAY_RRD)
	$(REPLAY_VENV)/bin/python tests/test_replay_rrd.py $(REPLAY_RRD)

# Opens a Rerun window (127.0.0.1 only) with the replay and its blueprint,
# paused at -100 ms; Space plays the loop at 0.02.
replay-view: replay-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(REPLAY_RRD)

# Replays of five real laser procedure runs from replay/kept-laser/, all
# slowed down 15 times. Each target fails if the run log breaks one of the
# replay's checks, then reads the recording back and checks it.
# Scene A: the eye moves while a spot is being fired; the shutter closes,
# the laser waits for the eye to be steady and goes on.
LASER_REPLAY_A_RRD := build/replay/laser-eye-moved.rrd
# Scene B: relay B is killed, the shutter timer closes, the eye moves
# while relay B is dead, relay B is restarted and the pattern goes on.
LASER_REPLAY_B_RRD := build/replay/laser-kill-move.rrd
# Scene C: the eye shakes the whole procedure and the aim follows every
# eye sample; the laser fires during microsaccades and hits, and closes
# only when the expected miss is over the aim limit.
LASER_REPLAY_C_RRD := build/replay/laser-shake.rrd
# Scene D: the eye shakes the whole procedure and relay B dies; the QNX
# shutter timer closes the laser, the eye makes a saccade the sink never
# hears, relay B is restarted and the first shots after it hit again.
LASER_REPLAY_D_RRD := build/replay/laser-shake-kill.rrd
# Scene E: the eye shakes the whole procedure and blinks once; the lid
# hides the eye, the shutter closes and cuts the pulse that was on, the
# laser waits and after the blink aims at the eye where it is now.
LASER_REPLAY_E_RRD := build/replay/laser-shake-blink.rrd

laser-replay-a-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/laser_replay_rrd.py --scene eye-moved \
		--log replay/kept-laser/calm-02.txt \
		--pose build/replay/arm-replay-pose --out $(LASER_REPLAY_A_RRD)
	$(REPLAY_VENV)/bin/python tests/test_laser_replay.py $(LASER_REPLAY_A_RRD) \
		replay/kept-laser/calm-02.txt

laser-replay-b-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/laser_replay_rrd.py --scene kill-move \
		--log replay/kept-laser/kill-move-01.txt \
		--faults replay/kept-laser/late-faults.txt \
		--pose build/replay/arm-replay-pose --out $(LASER_REPLAY_B_RRD)
	$(REPLAY_VENV)/bin/python tests/test_laser_replay.py $(LASER_REPLAY_B_RRD) \
		replay/kept-laser/kill-move-01.txt

laser-replay-c-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/laser_replay_rrd.py --scene shake \
		--log replay/kept-laser/shake-01.txt \
		--pose build/replay/arm-replay-pose --out $(LASER_REPLAY_C_RRD)
	$(REPLAY_VENV)/bin/python tests/test_laser_replay.py $(LASER_REPLAY_C_RRD) \
		replay/kept-laser/shake-01.txt

laser-replay-d-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/laser_replay_rrd.py --scene shake-kill \
		--log replay/kept-laser/shake-kill-01.txt \
		--faults replay/kept-laser/shake-kill-01-faults.txt \
		--pose build/replay/arm-replay-pose --out $(LASER_REPLAY_D_RRD)
	$(REPLAY_VENV)/bin/python tests/test_laser_replay.py $(LASER_REPLAY_D_RRD) \
		replay/kept-laser/shake-kill-01.txt

laser-replay-e-rrd: $(REPLAY_VENV)/bin/rerun build/replay/arm-replay-pose
	$(REPLAY_VENV)/bin/python scripts/laser_replay_rrd.py --scene shake-blink \
		--log replay/kept-laser/shake-blink-01.txt \
		--pose build/replay/arm-replay-pose --out $(LASER_REPLAY_E_RRD)
	$(REPLAY_VENV)/bin/python tests/test_laser_replay.py $(LASER_REPLAY_E_RRD) \
		replay/kept-laser/shake-blink-01.txt

# Each opens its replay in a Rerun window (127.0.0.1 only), paused at the
# start of the take, 0.1 s of real time before laser start; Space plays.
laser-replay-a-view: laser-replay-a-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_A_RRD) \
		--at-video-s=-1.5 --paused

laser-replay-b-view: laser-replay-b-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_B_RRD) \
		--at-video-s=-1.5 --paused

laser-replay-c-view: laser-replay-c-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_C_RRD) \
		--at-video-s=-1.5 --paused

laser-replay-d-view: laser-replay-d-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_D_RRD) \
		--at-video-s=-1.5 --paused

laser-replay-e-view: laser-replay-e-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_E_RRD) \
		--at-video-s=-1.5 --paused

# Scenes C, D and E with one panel alone, filling the space between the caption and
# the clock: for a full-screen take of the retina, or of the spots view
# with the signal path under it.
laser-replay-c-view-retina: laser-replay-c-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_C_RRD) \
		--at-video-s=-1.5 --paused --panel retina

laser-replay-c-view-spots: laser-replay-c-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_C_RRD) \
		--at-video-s=-1.5 --paused --panel spots

laser-replay-d-view-retina: laser-replay-d-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_D_RRD) \
		--at-video-s=-1.5 --paused --panel retina

laser-replay-d-view-spots: laser-replay-d-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_D_RRD) \
		--at-video-s=-1.5 --paused --panel spots

laser-replay-e-view-retina: laser-replay-e-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_E_RRD) \
		--at-video-s=-1.5 --paused --panel retina

laser-replay-e-view-spots: laser-replay-e-rrd
	$(REPLAY_VENV)/bin/python scripts/replay_view.py --rrd $(LASER_REPLAY_E_RRD) \
		--at-video-s=-1.5 --paused --panel spots
