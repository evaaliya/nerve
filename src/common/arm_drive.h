#ifndef ARM_DRIVE_H
#define ARM_DRIVE_H

/*
 * The arm in the sink. Two threads share struct arm_link:
 * the receive thread writes it, the model thread reads it. No locks:
 * the receive thread never waits for the model, so the arm cannot delay
 * an URGENT. The zone flag is one atomic word, written last; a joint
 * target is guarded by a sequence count (the reader retries).
 * No QNX headers and no clock: the caller passes the time.
 */

#include "arm_model.h"
#include "eye_track.h"
#include "signal_msg.h"

#include <stdint.h>

/*
 * Aim updates the receive thread makes: on each new eye position it sets
 * the scanner at once to where the eye is predicted to be then
 * (eye_track_predict at the arrival). A ring with one writer (the
 * receive thread) and one reader (the model thread, which files them
 * with their pulses); a full ring drops the update and counts it.
 */
#define ARM_AIM_RING 128

struct arm_aim {
    int64_t t_ns;
    int32_t x_um;
    int32_t y_um;
};

struct arm_link {
    /* Zone, written by the receive thread only. */
    int person_in;
    int64_t person_since_ns;
    int64_t event_ns;
    int64_t stop_issued_ns;
    /* Number of the URGENT that turned the zone on: the stop signal. */
    uint64_t stop_number;
    /* Issue time of the newest URGENT that set the zone. */
    int64_t zone_issued_ns;
    /*
     * Issue time of the newest URGENT of any kind: the zone sensor was
     * known at that time. The laser shutter needs it fresh.
     */
    int64_t urgent_issued_ns;
    /*
     * The shutter timer closed the shutter at silent_close_ns because no
     * URGENT newer than the one issued at silent_issued_ns came within
     * the URGENT deadline. Written by the timer thread only.
     */
    int64_t silent_issued_ns;
    int64_t silent_close_ns;
    /* How long before the deadline the shutter timer is set; 0 without one. Set once at start. */
    int64_t shutter_lead_ns;
    /* Network state lets the arm move (NORMAL, DEGRADED, RECOVERING). */
    int state_ok;
    int64_t state_since_ns;
    /* Joint target, odd seq while it is being written. */
    uint32_t target_seq;
    int64_t target_issued_ns;
    int32_t target_mrad[ARM_JOINTS];
    /* From the same COMMAND as the target: the laser is asked for, since when. */
    int laser_on;
    int64_t laser_start_ns;
    /*
     * Eye positions from URGENT with SIGNAL_ARM_EYE, and when the newest
     * arrived. Odd eye_seq while they are being written.
     */
    uint32_t eye_seq;
    struct eye_track eye;
    int64_t eye_arrived_ns;
    /* Aim updates of the receive thread; head written by it, tail by the reader. */
    struct arm_aim aim[ARM_AIM_RING];
    uint32_t aim_head;
    uint32_t aim_tail;
    uint32_t aim_lost;
};

struct arm_link_view {
    int person_in;
    int64_t person_since_ns;
    int64_t event_ns;
    int64_t stop_issued_ns;
    uint64_t stop_number;
    int state_ok;
    int64_t state_since_ns;
    int64_t urgent_issued_ns;
    int64_t silent_issued_ns;
    int64_t silent_close_ns;
    int64_t shutter_lead_ns;
    uint32_t target_seq;
    double target[ARM_JOINTS];
    int laser_on;
    int64_t laser_start_ns;
    /* 1 when eye and eye_arrived_ns were read whole; 0 keeps the last ones. */
    int eye_ok;
    struct eye_track eye;
    int64_t eye_arrived_ns;
};

/* Nobody in the zone, state not yet ok (the arm is held), no target. */
void arm_link_init(struct arm_link *link);

/*
 * An URGENT arrived at now_ns. A zone flag from an URGENT issued before
 * the one that last set the zone is ignored (two source threads may
 * race). 1 when this URGENT turned the zone on (the brake time is
 * now_ns), 0 otherwise. An URGENT with SIGNAL_ARM_EYE adds its eye
 * position to the track; one that also has SIGNAL_ARM_EYE_HIDDEN (a
 * blink) empties the track and marks it blind (eye_track_hide); a newer
 * one without SIGNAL_ARM_EYE empties the track (the positions are
 * offsets from one laser start).
 */
int arm_link_on_urgent(struct arm_link *link, const struct signal *sig,
                       int64_t now_ns);

/*
 * A COMMAND with a joint target. An older target than the last is
 * ignored. The laser request in the same COMMAND is kept with it.
 */
void arm_link_on_command(struct arm_link *link, const struct signal *sig);

/* The network state changed at now_ns; ok when it lets the arm move. */
void arm_link_on_state(struct arm_link *link, int ok, int64_t now_ns);

/*
 * The shutter timer fired at now_ns. It is armed lead_ns before the
 * URGENT deadline of the newest URGENT, because a timer fires on a
 * clock tick at or after the time it was set to. 1 when it closed the
 * shutter: no newer URGENT re-armed it (now_ns is at or past the newest
 * URGENT's issue time plus the deadline minus lead_ns) and it had not
 * closed for that URGENT yet. 0 for a stale expiry.
 */
int arm_link_on_shutter_timer(struct arm_link *link, int64_t now_ns,
                              int64_t lead_ns);

/* When the shutter timer should fire for the URGENT issued at issued_ns. */
int64_t arm_link_shutter_due(int64_t issued_ns, int64_t lead_ns);

void arm_link_read(const struct arm_link *link, struct arm_link_view *view);

/*
 * The model thread takes the aim updates the receive thread made since
 * the last call, oldest first, at most cap. Returns how many.
 */
int arm_link_take_aim(struct arm_link *link, struct arm_aim *out, int cap);

/* One stop after "person in", printed by the sink once the arm rests. */
struct arm_stop_report {
    int64_t event_ns;
    int64_t issued_ns;
    int64_t brake_ns;
    int64_t stopped_ns;
    double speed_m_s;
    double reaction_m;
    double braking_m;
    double eye_at_event_m;
    double eye_at_brake_m;
    double eye_at_stop_m;
    /* 1 when the tool rests short of the eye. */
    int before_eye;
    /* 1 when it rests at least ARM_STOP_MARGIN_M from the eye. */
    int in_margin;
    /* 1 when the brake let go before the arm came to rest. */
    int released_early;
};

#define ARM_HISTORY 256

enum arm_brake_reason {
    ARM_BRAKE_NONE = 0,
    ARM_BRAKE_PERSON = 1,
    ARM_BRAKE_STATE = 2
};

/*
 * The track for the replay: the tool's eye distance on a fixed
 * grid of model time from the start of an approach (the first step with
 * a joint target unlike the last) to its end. Points are computed on the
 * grid even when a model step comes late. The model thread writes it;
 * count and end are published with release stores, so another thread
 * may read the points below count at any time.
 */
#define ARM_TRACK_STEP_NS 2000000LL
#define ARM_TRACK_CAP 1024
/* At or under this distance the tool touches the eye (as before_eye). */
#define ARM_TOUCH_M 1e-6

enum arm_track_end {
    ARM_TRACK_OPEN = 0,
    /* The arm rests after a brake while the person is in the zone. */
    ARM_TRACK_STOP = 1,
    /* The tool reached the eye. */
    ARM_TRACK_TOUCH = 2,
    /* ARM_TRACK_CAP points and neither. */
    ARM_TRACK_FULL = 3
};

struct arm_track {
    int active;
    int64_t start_ns;
    int64_t next_ns;
    double last_speed;
    unsigned count;
    int end;
    /* The brake during this track: when, and why (enum arm_brake_reason). */
    int64_t brake_ns;
    int brake_by;
    /* The URGENT that braked, when the person braked it; else 0. */
    uint64_t stop_number;
    /* When the tool reached the eye, to the grid step; else 0. */
    int64_t touch_ns;
    int32_t eye_um[ARM_TRACK_CAP];
};

const char *arm_track_end_name(int end);
const char *arm_brake_reason_name(int reason);

struct arm_drive {
    struct arm_state arm;
    struct arm_track track;
    uint32_t target_seq_seen;
    enum arm_brake_reason reason;
    int report_due;
    struct arm_stop_report pending;
    unsigned person_stops;
    unsigned state_stops;
    /* Model time, tool path and eye distance at each update. */
    int64_t hist_t[ARM_HISTORY];
    double hist_eye[ARM_HISTORY];
    unsigned hist_next;
    unsigned hist_count;
};

/* At rest at home, braked until the state lets it move. */
void arm_drive_init(struct arm_drive *drive, int64_t now_ns);

/*
 * One model step: take the link, brake or release, advance to now_ns.
 * 1 when a stop after "person in" is complete; *out holds it.
 */
int arm_drive_update(struct arm_drive *drive, const struct arm_link_view *view,
                     int64_t now_ns, struct arm_stop_report *out);

#endif
