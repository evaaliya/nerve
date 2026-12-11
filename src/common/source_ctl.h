#ifndef SOURCE_CTL_H
#define SOURCE_CTL_H

/*
 * Commands and issue timing for source. No QNX headers and no clock:
 * the caller passes the time and performs the send, so the host tests
 * run this code as it is.
 */

#include "eye_model.h"
#include "signal_msg.h"

#include <stddef.h>
#include <stdint.h>

#define SOURCE_DEV_PATH "/dev/signal-source"

/* Class periods for live mode. The counted burst does not use them. */
#define SOURCE_URGENT_PERIOD_NS 20000000LL
#define SOURCE_COMMAND_PERIOD_NS 800000000LL
#define SOURCE_BACKGROUND_PERIOD_NS 500000000LL

/* One timer wakes the live source this often. */
#define SOURCE_TICK_NS 10000000LL

/*
 * One batch, repeated for as long as flood stays on.
 * 72 is larger than the ordinary queue of 64. A batch every 50 ms is
 * 1440 BACKGROUND a second, faster than the relay chain forwards them,
 * so the queue does not drain between batches.
 * The counted burst does not use this.
 */
#define SOURCE_FLOOD_PERIOD_NS 50000000LL
#define SOURCE_FLOOD_BATCH 72u

/*
 * Issued numbers the flood may never take, so URGENT, COMMAND, and
 * ordinary BACKGROUND keep their place in the ring of numbers that are
 * not closed yet. Closes empty that ring every 250 ms, so the flood
 * reaches this only when closes stop coming back; it then turns itself
 * off and may be turned on again. 2048 is about 38 s of
 * the live schedule (53 signals a second).
 */
#define SOURCE_FLOOD_RESERVE 2048u

/* What the planner sends the arm in COMMAND. */
enum source_arm_plan {
    SOURCE_ARM_HOME = 0,
    SOURCE_ARM_EYE = 1,
    /* Eye and home in turn, one leg per COMMAND. */
    SOURCE_ARM_CYCLE = 2,
    /* The treatment pose, 30 mm from the eye (arm_treat_pose). */
    SOURCE_ARM_TREAT = 3
};

/* Set by a command that must be issued now, not on the next schedule time. */
#define SOURCE_WAKE_URGENT 1u
#define SOURCE_WAKE_COMMAND 2u
/* "person plan": the zone sensor waits for the planned point. */
#define SOURCE_WAKE_PLAN 4u

struct source_control {
    int live;
    int flood;
    int urgent_on;
    int stop;
    /* When "stop" arrived (CLOCK_MONOTONIC ns); 0 before it. */
    int64_t stop_ns;
    /* The zone sensor: 1 while a person is in the zone. */
    int person_in;
    /* When the "person in" now in force arrived (CLOCK_MONOTONIC ns). */
    int64_t person_event_ns;
    enum source_arm_plan arm_plan;
    /* In the cycle plan, 1 when the next COMMAND goes to the eye. */
    int cycle_to_eye;
    /*
     * 1 from "laser start" until the arm is sent anywhere by an arm
     * command; laser_start_ns is when "laser start" arrived.
     */
    int laser_on;
    int64_t laser_start_ns;
    /* The simulated eye: offsets from "laser start" (eye drift, eye jump). */
    struct eye_model eye;
    /* SOURCE_WAKE_* from the last command; the caller clears it. */
    unsigned wake;
    uint64_t issued_urgent;
    uint64_t issued_command;
    uint64_t issued_background;
    char error[96];
};

void source_ctl_init(struct source_control *ctl, int live);

/* 0 when the command is applied. -1 when it is rejected; flags other
 * than error are unchanged. A NULL ctl is rejected. */
int source_ctl_apply(struct source_control *ctl, const char *text);

/*
 * The same, with the time the command arrived: "person in" keeps it as
 * the event time. "person in" while a person is already in, and
 * "person out" while nobody is, change nothing and wake nothing. Zone
 * commands set SOURCE_WAKE_URGENT, arm commands SOURCE_WAKE_COMMAND.
 * "person plan" sets SOURCE_WAKE_PLAN and nothing else; it is rejected
 * while a person is in.
 * "eye moved" and "eye steady" are the same commands as "person in" and
 * "person out": the eye tracker is the zone sensor of the treatment.
 * "laser start" needs the treatment plan ("arm treat") and is rejected
 * while a procedure is already asked for; any arm command ends it.
 * "laser start" also sets the origin of the simulated eye.
 * "eye drift <um_per_s> <angle_deg>" sets the eye's drift;
 * "eye jump <dx_um> <dy_um>" sets the vector the next "eye moved" moves
 * the eye by (0 0, the default, moves it nowhere). Numbers that do not
 * parse or are out of range are rejected.
 * "eye shake <seed>" starts the tremor, the wandering drift and the
 * microsaccades laid out from seed (0..4294967295); it needs "laser
 * start" first and is rejected while the eye already shakes.
 * "eye shake off" stops it where it is.
 * "eye shake <seed> blink" is the same shake plus one blink laid out from
 * the same seed (eye_model_shake_blink). "eye blink <ms>" starts a blink
 * of 1..EYE_BLINK_CMD_MAX_MS ms now; it needs "laser start" and is
 * rejected while a blink is on.
 */
int source_ctl_apply_at(struct source_control *ctl, const char *text,
                        int64_t now_ns);

/*
 * The arm part of the next signal of class_id. URGENT: the zone sensor,
 * and SIGNAL_ARM_EYE while the laser is asked for (source_ctl_stamp_eye
 * fills eye_um once the issue time is known).
 * COMMAND: the joint target of the plan; the cycle plan turns to the
 * other leg each time. Other classes carry nothing. A NULL ctl or out
 * leaves out zeroed when out is given.
 */
void source_ctl_arm_payload(struct source_control *ctl, uint32_t class_id,
                            struct signal_arm *out);

/*
 * An URGENT payload with SIGNAL_ARM_EYE gets the eye at issued_ns from
 * eye (a copy taken with the payload); while a blink is on then, it gets
 * SIGNAL_ARM_EYE_HIDDEN and no position. Other payloads are unchanged.
 */
void source_ctl_stamp_eye(const struct eye_model *eye, int64_t issued_ns,
                          struct signal_arm *arm);

void source_ctl_note_issued(struct source_control *ctl, uint32_t class_id);

/* Bytes written, excluding the NUL. -1 when the buffer is too small. */
int source_ctl_status(const struct source_control *ctl, char *buf, size_t cap);

/*
 * The class to send now, most urgent first. 0 when none is due.
 * A class is due on the tick nearest its time: now + half a tick has
 * reached it. Its next time is the previous time plus its period, so
 * the schedule does not drift with the tick; times already
 * passed by more than a period are skipped, not caught up in a burst.
 * The first time (next 0) starts the schedule at now + period. A muted
 * URGENT is skipped and its next time stays, so restore does not wait
 * out a period that already passed. next_ns is indexed by class id - 1.
 */
uint32_t source_schedule_take(const struct source_control *ctl, int64_t now_ns,
                              int64_t next_ns[3]);

/* The class starts its schedule again: its next time is now + period. */
/*
 * Starts the schedule on the tick grid: the timer that wakes the source
 * fires at tick_origin_ns + k * SOURCE_TICK_NS, and the first URGENT time
 * is tick_origin_ns + SOURCE_URGENT_PERIOD_NS, on that grid. The URGENT
 * period is a whole number of ticks, so every later URGENT time is on
 * the grid too and is taken on its own tick, half a tick from either
 * neighbour. Started from the time of a first wake instead, the schedule
 * could fall half a tick off the grid; a fraction of a millisecond of
 * tick jitter then issued an URGENT 5 ms early or 5 ms late, and two
 * URGENTs came 30 ms apart. COMMAND and BACKGROUND start at their first
 * take, as before. A NULL next_ns is ignored.
 */
void source_schedule_start(int64_t next_ns[3], int64_t tick_origin_ns);

void source_schedule_restart(uint32_t class_id, int64_t now_ns,
                             int64_t next_ns[3]);

/* BACKGROUND signals to put in the next batch. 0 when flood is off,
 * the clock is missing, or the period has not elapsed. When a batch is
 * due, *next_ns becomes now_ns plus the period. There is no episode cap:
 * flood stays on until the caller turns it off. */
unsigned source_flood_due(int flood, int64_t now_ns, int64_t *next_ns);

/*
 * Flood signals that may still be issued, at most want. 0 once waiting
 * (numbers not closed yet) plus SOURCE_FLOOD_RESERVE reaches cap, or
 * when cap is not larger than the reserve.
 */
unsigned source_flood_room(unsigned long waiting, unsigned long cap,
                           unsigned want);

/* What came back of the dead source's mode. */
enum source_mode_restore {
    /* The whole mode is back (normal, flood, mute, or flood+mute). */
    SOURCE_RESTORE_ALL = 0,
    /* Mute came back, flood did not: there was no room for it. */
    SOURCE_RESTORE_NO_FLOOD = 1,
    /* The book held no mode: the mode is normal. */
    SOURCE_RESTORE_UNKNOWN = 2
};

/*
 * A restarted source takes the mode the dead one left in its book.
 * known is 0 when the book held no mode. Flood comes back only when
 * source_flood_room would let it issue at least one signal with waiting
 * numbers not closed yet out of cap; otherwise it would stop itself at
 * once, so it stays off and the line says why. stop, the issued counts,
 * and error are not touched. line gets one English sentence for the log
 * (may be NULL). A NULL ctl is SOURCE_RESTORE_UNKNOWN.
 */
enum source_mode_restore source_ctl_restore_mode(struct source_control *ctl,
                                                 int known, int flood,
                                                 int urgent_on,
                                                 unsigned long waiting,
                                                 unsigned long cap,
                                                 char *line, size_t line_cap);

/*
 * 1 when a send that began at since_ns has waited longer than limit_ns
 * at now_ns: the next node took the signal and does not answer, and the
 * send time limit cannot free it (a name_attach channel only gets an
 * unblock pulse). since_ns 0 is no send
 * in progress. 0 otherwise.
 */
int source_send_stuck(int64_t since_ns, int64_t now_ns, int64_t limit_ns);

#endif
