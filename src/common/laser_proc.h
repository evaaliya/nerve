#ifndef LASER_PROC_H
#define LASER_PROC_H

/*
 * A retinal laser procedure on a fixed pattern. The arm holds the laser
 * head still at the treatment pose; a scanner inside the head places
 * the spots, so the arm does not move between them. The scanner follows
 * the eye all the time, also during a pulse: the aim is the spot plus
 * where the eye is predicted to be (eye_track), set again on every new
 * eye position (by the receive thread, at once) and on every model step;
 * the scanner holds the last aim until the next update. The shutter opens only while the gate is open, and
 * closes when the eye moves, when the tracker cannot see the eye (a
 * blink; it opens again only after two visible positions), when the aim may miss the eye by more
 * than LASER_AIM_TOL_UM before the next eye position comes, when no URGENT has told the eye was steady
 * within the URGENT deadline, or when the network leaves the states
 * that let the arm move. On silence
 * a timer outside this module closes it (arm_link_on_shutter_timer);
 * the model step closes it only if that timer has not.
 * No QNX headers and no clock: the caller passes the time, as in
 * arm_drive. The model thread calls laser_update after arm_drive_update.
 */

#include "arm_drive.h"
#include "eye_track.h"

#include <stddef.h>
#include <stdint.h>

/* The pattern: 5 x 5 spots, 400 um apart on the retina. */
#define LASER_GRID 5
#define LASER_SPOTS (LASER_GRID * LASER_GRID)
#define LASER_SPACING_UM 400
/* Pattern lasers fire 10-20 ms pulses, where single-spot lasers use 100-200 ms. */
#define LASER_PULSE_NS 20000000LL
/* Pause between the end of one pulse and the start of the next. */
#define LASER_GAP_NS 30000000LL
/* The head counts as in place within this of the treatment distance. */
#define LASER_POSE_TOL_M 0.0001
/* A quarter of a 200 um spot and an eighth of the 400 um spacing. */
#define LASER_AIM_TOL_UM 50

enum laser_phase {
    LASER_IDLE = 0,
    LASER_RUNNING = 1,
    LASER_DONE = 2
};

enum laser_spot_state {
    LASER_SPOT_WAITING = 0,
    /* The whole pulse was delivered. */
    LASER_SPOT_FULL = 1,
    /* The shutter closed during the pulse; the spot is not fired again. */
    LASER_SPOT_CUT = 2
};

enum laser_event_kind {
    LASER_EV_START = 1,
    /* A spot got its whole pulse. */
    LASER_EV_FIRED = 2,
    /* "eye moved" reached the sink while the procedure ran. */
    LASER_EV_EYE = 3,
    /* The network left the states that let the arm move. */
    LASER_EV_HELD = 4,
    /* The shutter closed during a pulse because the head left its place. */
    LASER_EV_PLACE = 5,
    /* The first pulse after the shutter was held closed. */
    LASER_EV_RESUMED = 6,
    LASER_EV_DONE = 7,
    /* The arm was sent elsewhere before the pattern was finished. */
    LASER_EV_ABORT = 8,
    /* No URGENT told the eye was steady within the URGENT deadline. */
    LASER_EV_SILENT = 9,
    /* The expected miss went over LASER_AIM_TOL_UM (laser_expected_miss_um). */
    LASER_EV_FAST = 10,
    /*
     * The tracker cannot see the eye (a blink): the gate closed when the
     * position that said so arrived.
     */
    LASER_EV_BLINK = 11
};

struct laser_event {
    int kind;
    /* Spot number 1..25 the event is about (0 when none). */
    int spot;
    /* 1 when a pulse was cut by this event. */
    int cut;
    /*
     * LASER_EV_EYE: when the shutter closed and how long a pulse ran after
     * the move. LASER_EV_FAST, LASER_EV_BLINK: when the gate closed.
     */
    int64_t close_ns;
    int64_t exposure_ns;
    /*
     * LASER_EV_EYE: when the eye moved (source clock, the same guest
     * clock), when the URGENT that told it was issued, and how long the
     * laser stayed allowed to fire between the move and close_ns.
     */
    int64_t moved_ns;
    int64_t issued_ns;
    int64_t allowed_ns;
    /* LASER_EV_SILENT: how old the newest URGENT was when the shutter closed. */
    int64_t age_ns;
    /* LASER_EV_SILENT: 1 when the shutter timer closed it, 0 the model step. */
    int by_timer;
    /* LASER_EV_FAST: the eye's speed from the two newest positions, um/s. */
    int64_t speed_um_s;
    /* LASER_EV_FAST: the expected miss that closed the gate, um. */
    double miss_um;
    /*
     * LASER_EV_RESUMED: when the pulse began, and the newest eye position
     * it aims from: its URGENT's issue time and when it arrived (0 when
     * there is none).
     */
    int64_t start_ns;
    int64_t eye_issued_ns;
    int64_t eye_arrived_ns;
};

#define LASER_EVENTS_MAX 8

/*
 * Aim updates kept per spot during its pulse, for the check outside the
 * sink. A 20 ms pulse gets one at its start, one per 2 ms model step and
 * one per eye position (every 2 ms): about 21.
 */
#define LASER_AIM_UPDATES_MAX 32

/* Intervals the laser was allowed to fire, kept for the check outside the sink. */
#define LASER_ALLOWED_MAX 64

struct laser_proc {
    /* The caller's step: a pulse begins only if the tracker stays fresh that long. */
    int64_t step_ns;
    int phase;
    /* Start time of the request this procedure answers; -1 before any. */
    int64_t start_seen_ns;
    int64_t started_ns;
    int64_t done_ns;
    /* Next spot index 0..25. */
    int next;
    int spot_state[LASER_SPOTS];
    /* Pulses begun per spot; more than 1 would be a spot fired twice. */
    int pulses[LASER_SPOTS];
    /* When each spot's pulse began and ended (0 when it had none). */
    int64_t spot_start_ns[LASER_SPOTS];
    int64_t spot_end_ns[LASER_SPOTS];
    /*
     * Where the eye was predicted to be when each spot's pulse began, um:
     * the scanner aimed at the spot plus this for the whole pulse.
     */
    int32_t aim_x_um[LASER_SPOTS];
    int32_t aim_y_um[LASER_SPOTS];
    /*
     * Every aim update during each spot's pulse (the first is the one at
     * its start): when, and the predicted eye offset in um. Updates that
     * did not fit are counted in aim_overflow.
     */
    int aim_n[LASER_SPOTS];
    int64_t aim_t_ns[LASER_SPOTS][LASER_AIM_UPDATES_MAX];
    int32_t aim_ux_um[LASER_SPOTS][LASER_AIM_UPDATES_MAX];
    int32_t aim_uy_um[LASER_SPOTS][LASER_AIM_UPDATES_MAX];
    int aim_overflow;
    /* The eye positions as last read whole, and when the newest arrived. */
    struct eye_track eye;
    int64_t eye_arrived_ns;
    /* 1 while the expected miss is over LASER_AIM_TOL_UM. */
    int last_fast;
    /* 1 while the tracker cannot see the eye, or the track restarts after it. */
    int last_blind;
    /* The pulse now open. */
    int pulse_on;
    int64_t pulse_start_ns;
    /* The last pulse that ended, whole or cut. */
    int64_t last_start_ns;
    int64_t last_end_ns;
    int have_last;
    /* 1 after the shutter was held closed, until the next pulse. */
    int held;
    /* Zone and state as last seen, for their changes. */
    int last_person;
    int last_state_ok;
    int last_heard;
    /* The protocol. */
    int full;
    int cut;
    int twice;
    int while_eye_moved;
    int while_state_bad;
    int while_fast;
    /* Pulses begun while the eye was not visible (the gate makes it 0). */
    int while_blind;
    /* Times a blink closed the gate (LASER_EV_BLINK). */
    int blink_closes;
    /* Times the speed closed the gate (LASER_EV_FAST). */
    int fast_closes;
    int eye_events;
    int64_t max_exposure_ns;
    int64_t max_allowed_ns;
    /*
     * When the laser was allowed to fire: the gate was open, so a pulse
     * could begin or go on (also in the pause between pulses). An
     * interval ends at the time the shutter closed (the receive or timer
     * thread's time), not at the model step that saw it.
     */
    int allowed_on;
    int64_t allowed_open_ns;
    int allowed_n;
    int allowed_overflow;
    int64_t allowed_start_ns[LASER_ALLOWED_MAX];
    int64_t allowed_end_ns[LASER_ALLOWED_MAX];
};

/* step_ns is the period the caller calls laser_update at. */
void laser_init(struct laser_proc *lp, int64_t step_ns);

/*
 * 1 when the eye tracker was heard recently enough: the newest URGENT,
 * by its issue time, is within the URGENT deadline at now_ns, and the
 * shutter timer has not closed the shutter for it. An URGENT shows the
 * eye as it was when it was issued, so a move after a silent link gets
 * at most that deadline of pulse.
 */
int laser_tracker_heard(const struct arm_link_view *view, int64_t now_ns);

/*
 * When the shutter closed for silence: the shutter timer's time if it
 * fired for the newest URGENT, else now_ns once the deadline has passed
 * (the model step as a fallback), else -1 while the tracker is heard.
 * by_timer, when not NULL, tells which.
 */
int64_t laser_silent_close(const struct arm_link_view *view, int64_t now_ns,
                           int *by_timer);

/* Spot n (1..25): place on the retina in um from the centre, row by row from the top left. */
void laser_spot_xy(int n, int *x_um, int *y_um);

/*
 * 1 when the head is in place: eye distance within LASER_POSE_TOL_M of
 * ARM_TREAT_DISTANCE_M, the arm rests, and the brake is off.
 */
int laser_head_in_place(const struct arm_state *arm);

/*
 * How far the aim may be off the eye before the next eye position comes:
 * the speed from the two newest positions times the age of the newest
 * (now_ns minus its issue time) plus EYE_SAMPLE_NS, in um. It counts as
 * if the prediction did not help until then, so it errs on the safe side.
 */
double laser_expected_miss_um(const struct laser_proc *lp, int64_t now_ns);

/* 1 when laser_expected_miss_um is over LASER_AIM_TOL_UM: we cannot follow. */
int laser_eye_fast(const struct laser_proc *lp, int64_t now_ns);

/*
 * 1 while the newest eye sample said the eye is not visible, and after
 * it until two visible samples came (eye_track_blind).
 */
int laser_eye_blind(const struct laser_proc *lp);

/*
 * 1 when a pulse may go on: the head is in place, the eye has not moved
 * (zone clear), the eye is visible (laser_eye_blind 0), the expected
 * miss is within LASER_AIM_TOL_UM, the tracker was heard, and
 * the state is ok. A pulse
 * begins only if, in addition, the tracker stays heard until the next
 * step, so the shutter timer does not cut a pulse just begun.
 */
int laser_gate(const struct laser_proc *lp, const struct arm_link_view *view,
               const struct arm_state *arm, int64_t now_ns);

/*
 * One model step at now_ns. view is what the model thread read this
 * step, arm the model after arm_drive_update. Events go to out (at
 * most cap, in the order they happened); returns how many.
 */
int laser_update(struct laser_proc *lp, const struct arm_link_view *view,
                 const struct arm_state *arm, int64_t now_ns,
                 struct laser_event *out, int cap);

/*
 * The pulse times on the model clock, for a check outside the sink:
 * "sink: laser pulses limit_ns L NN:START-END ...", ending in a newline.
 * -1 if it does not fit.
 */
int laser_pulse_line(const struct laser_proc *lp, char *buf, size_t cap);

/*
 * An aim update at t_ns: the scanner was set to the spot plus x,y (the
 * predicted eye offset). Kept with the pulse that was on at t_ns (the
 * one open now, or the last one that ended); 0 when kept, 1 when no
 * pulse was on then, -1 when that spot has no room (aim_overflow).
 */
int laser_aim_note(struct laser_proc *lp, int64_t t_ns, int32_t x_um,
                   int32_t y_um);

/*
 * The aim updates of spot n (1..25) during its pulse, in time order, on
 * the model clock, for a check outside the sink:
 * "sink: laser aim NN: T1:X1,Y1 T2:X2,Y2 ...", X,Y the predicted eye
 * offset in um (without the spot's own place), ending in a newline.
 * 0 for a spot without a pulse, -1 if it does not fit.
 */
int laser_aim_line(const struct laser_proc *lp, int n, char *buf, size_t cap);

/*
 * How long the laser was allowed to fire between from_ns and to_ns,
 * counting an interval still open as open until to_ns.
 */
int64_t laser_allowed_between(const struct laser_proc *lp, int64_t from_ns,
                              int64_t to_ns);

/*
 * The intervals the laser was allowed to fire, on the model clock:
 * "sink: laser allowed limit_ns L N:START-END ...", with " overflow" at
 * the end when more than LASER_ALLOWED_MAX did not fit, ending in a
 * newline. -1 if it does not fit in buf.
 */
int laser_allowed_line(const struct laser_proc *lp, char *buf, size_t cap);

/* One English line for an event, ending in a newline. -1 if it does not fit. */
int laser_event_line(const struct laser_proc *lp, const struct laser_event *ev,
                     char *buf, size_t cap);

#endif
