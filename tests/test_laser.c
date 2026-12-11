#include "arm_drive.h"
#include "arm_model.h"
#include "laser_proc.h"
#include "signal_msg.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

static void expect_int(const char *name, long long got, long long want)
{
    if (got == want) {
        printf("PASS %s\n", name);
        return;
    }
    printf("FAIL %s (got %lld, want %lld)\n", name, got, want);
    failures++;
}

static void expect_near(const char *name, double got, double want, double tol)
{
    if (fabs(got - want) <= tol) {
        printf("PASS %s\n", name);
        return;
    }
    printf("FAIL %s (got %.6f, want %.6f +- %.6f)\n", name, got, want, tol);
    failures++;
}

static void expect_text(const char *name, const char *got, const char *want)
{
    if (strcmp(got, want) == 0) {
        printf("PASS %s\n", name);
        return;
    }
    printf("FAIL %s\n  got:  %s  want: %s", name, got, want);
    failures++;
}

#define MS 1000000LL
#define STEP (2 * MS)
#define LOG_CAP 256
/* The source issues URGENT about every 20 ms; it arrives 1 ms later. */
#define HEARTBEAT (20 * MS)
#define PULSES_CAP 64
/* The shutter timer is armed one clock tick (1 ms) before the deadline. */
#define TICK MS

/* The sink's model thread on the host: link, arm, laser, 2 ms steps. */
struct sim {
    struct arm_link link;
    struct arm_drive drive;
    struct laser_proc lp;
    int64_t t;
    int64_t issued;
    /* The eye as the tracker sees it, and the heartbeat of URGENT. */
    int moved;
    int64_t moved_event;
    int link_up;
    int64_t last_beat;
    /* Every pulse that ended: start and end. */
    int64_t pulse_s[PULSES_CAP];
    int64_t pulse_e[PULSES_CAP];
    int pulses;
    int was_on;
    /* Every laser event with the step it came in. */
    struct laser_event ev[LOG_CAP];
    int64_t ev_t[LOG_CAP];
    int n;
    /* Steps on which a pulse was open while the arm moved. */
    int pulse_while_moving;
    /* Pulse starts, by step time. */
    int64_t first_pulse_ns;
    /* 1: the shutter timer runs, as in the sink; 0: only the model step. */
    int timer_on;
    /* Added to the next step only: a step that comes late. */
    int64_t late;
    /*
     * 1: URGENT carry the eye (SIGNAL_ARM_EYE). The eye moves in straight
     * pieces: from eye_tb[k] it is at eye_x[k],eye_y[k] and moves at
     * eye_vx[k],eye_vy[k] um/s, until the next piece begins. Before any
     * piece it is at 0,0.
     */
    int eye_on;
    int eye_n;
    int64_t eye_tb[8];
    double eye_x[8];
    double eye_y[8];
    double eye_vx[8];
    double eye_vy[8];
    /* 1: an eye sample every step (2 ms), as the source's eye sample timer. */
    int samples;
    /* A blink: URGENT issued in [blink_from, blink_to) say the eye is not visible. */
    int64_t blink_from;
    int64_t blink_to;
};

static void eye_at(const struct sim *s, int64_t t, double *x, double *y)
{
    int k = s->eye_n - 1;
    double dt;

    while (k >= 0 && s->eye_tb[k] > t) {
        k--;
    }
    if (k < 0) {
        *x = 0.0;
        *y = 0.0;
        return;
    }
    dt = (double)(t - s->eye_tb[k]) / 1e9;
    *x = s->eye_x[k] + s->eye_vx[k] * dt;
    *y = s->eye_y[k] + s->eye_vy[k] * dt;
}

/* From t on the eye moves at vx,vy um/s; its place does not jump. */
static void eye_speed(struct sim *s, int64_t t, double vx, double vy)
{
    int k = s->eye_n;

    if (k >= 8) {
        return;
    }
    eye_at(s, t, &s->eye_x[k], &s->eye_y[k]);
    s->eye_tb[k] = t;
    s->eye_vx[k] = vx;
    s->eye_vy[k] = vy;
    s->eye_n++;
}

static int32_t um(double v)
{
    return (int32_t)(v < 0.0 ? v - 0.5 : v + 0.5);
}

static int32_t mrad(double rad)
{
    double m = rad * 1000.0;

    return (int32_t)(m < 0.0 ? m - 0.5 : m + 0.5);
}

static void command_treat(struct sim *s, int laser, int64_t laser_start)
{
    struct signal sig;
    double q[ARM_JOINTS];

    arm_treat_pose(q);
    memset(&sig, 0, sizeof sig);
    sig.class_id = SIGNAL_CLASS_COMMAND;
    sig.issued_ns = ++s->issued;
    sig.arm.flags = SIGNAL_ARM_TARGET | (laser ? SIGNAL_ARM_LASER : 0u);
    sig.arm.joint_mrad[0] = mrad(q[0]);
    sig.arm.joint_mrad[1] = mrad(q[1]);
    sig.arm.joint_mrad[2] = mrad(q[2]);
    sig.arm.event_ns = laser_start;
    arm_link_on_command(&s->link, &sig);
}

static void send_urgent(struct sim *s, int64_t issued, int64_t now_ns)
{
    struct signal sig;

    memset(&sig, 0, sizeof sig);
    sig.class_id = SIGNAL_CLASS_URGENT;
    sig.issued_ns = issued;
    sig.arm.flags = s->moved ? SIGNAL_ARM_PERSON_IN : 0u;
    sig.arm.event_ns = s->moved_event;
    if (s->eye_on) {
        double x;
        double y;

        eye_at(s, issued, &x, &y);
        sig.arm.flags |= SIGNAL_ARM_EYE;
        sig.arm.eye_um[0] = um(x);
        sig.arm.eye_um[1] = um(y);
        if (issued >= s->blink_from && issued < s->blink_to) {
            sig.arm.flags |= SIGNAL_ARM_EYE_HIDDEN;
            sig.arm.eye_um[0] = 0;
            sig.arm.eye_um[1] = 0;
        }
    }
    (void)arm_link_on_urgent(&s->link, &sig, now_ns);
}

/*
 * The eye tracker says moved (1) or steady (0) at event_ns; source issues
 * that URGENT at once and it arrives at now_ns, unless the link is down.
 */
static void eye(struct sim *s, int moved, int64_t event_ns, int64_t now_ns)
{
    s->moved = moved;
    s->moved_event = event_ns;
    if (s->link_up) {
        send_urgent(s, event_ns, now_ns);
    }
}

/* Pulse time inside [a, b], from every pulse that ended. */
static int64_t pulse_time_in(const struct sim *s, int64_t a, int64_t b)
{
    int64_t sum = 0;
    int i;

    for (i = 0; i < s->pulses; i++) {
        int64_t lo = s->pulse_s[i] > a ? s->pulse_s[i] : a;
        int64_t hi = s->pulse_e[i] < b ? s->pulse_e[i] : b;

        if (hi > lo) {
            sum += hi - lo;
        }
    }
    return sum;
}

static void step(struct sim *s)
{
    struct arm_link_view v;
    struct arm_stop_report r;
    struct laser_event ev[LASER_EVENTS_MAX];
    int k;
    int n;

    s->t += STEP + s->late;
    s->late = 0;
    /* The shutter timer fires between steps, at its own time. */
    if (s->timer_on && s->link.urgent_issued_ns > 0) {
        int64_t due = arm_link_shutter_due(s->link.urgent_issued_ns, TICK);

        if (due <= s->t) {
            (void)arm_link_on_shutter_timer(&s->link, due, TICK);
        }
    }
    if (s->link_up && s->t - s->last_beat >= HEARTBEAT) {
        send_urgent(s, s->t - MS, s->t);
        s->last_beat = s->t;
    }
    if (s->samples && s->link_up && s->t - s->last_beat < HEARTBEAT) {
        send_urgent(s, s->t - MS, s->t);
    }
    arm_link_read(&s->link, &v);
    /* As the sink: the aim updates of the receive thread go to their pulse. */
    {
        struct arm_aim aim[ARM_AIM_RING];
        int got = arm_link_take_aim(&s->link, aim, ARM_AIM_RING);

        for (k = 0; k < got; k++) {
            (void)laser_aim_note(&s->lp, aim[k].t_ns, aim[k].x_um, aim[k].y_um);
        }
    }
    (void)arm_drive_update(&s->drive, &v, s->t, &r);
    n = laser_update(&s->lp, &v, &s->drive.arm, s->t, ev, LASER_EVENTS_MAX);
    for (k = 0; k < n && s->n < LOG_CAP; k++) {
        s->ev[s->n] = ev[k];
        s->ev_t[s->n] = s->t;
        s->n++;
    }
    if (s->lp.pulse_on && (s->drive.arm.speed != 0.0 || s->drive.arm.brake)) {
        s->pulse_while_moving++;
    }
    if (s->was_on && !s->lp.pulse_on && s->pulses < PULSES_CAP) {
        s->pulse_s[s->pulses] = s->lp.last_start_ns;
        s->pulse_e[s->pulses] = s->lp.last_end_ns;
        s->pulses++;
    }
    s->was_on = s->lp.pulse_on;
    if (s->lp.pulse_on && s->first_pulse_ns == 0) {
        s->first_pulse_ns = s->lp.pulse_start_ns;
    }
}

static void run_until(struct sim *s, int64_t t)
{
    while (s->t + STEP <= t) {
        step(s);
    }
}

/* Network NORMAL, the arm sent to the treatment pose and left to rest there. */
static void setup(struct sim *s)
{
    memset(s, 0, sizeof *s);
    arm_link_init(&s->link);
    arm_drive_init(&s->drive, 0);
    laser_init(&s->lp, STEP);
    s->link_up = 1;
    s->timer_on = 1;
    s->link.shutter_lead_ns = TICK;
    arm_link_on_state(&s->link, 1, 0);
    command_treat(s, 0, 0);
    while (!laser_head_in_place(&s->drive.arm) && s->t < 5000 * MS) {
        step(s);
    }
}

/* The first event of a kind from index from on; -1 when none. */
static int find(const struct sim *s, int kind, int from)
{
    int i;

    for (i = from; i < s->n; i++) {
        if (s->ev[i].kind == kind) {
            return i;
        }
    }
    return -1;
}

static int count(const struct sim *s, int kind)
{
    int i;
    int c = 0;

    for (i = 0; i < s->n; i++) {
        c += s->ev[i].kind == kind;
    }
    return c;
}

/* Every spot pulsed at most once, and every spot is full or cut. */
static void expect_protocol(const char *what, const struct sim *s, int full, int cut)
{
    char name[160];
    int i;
    int most = 0;
    int waiting = 0;

    for (i = 0; i < LASER_SPOTS; i++) {
        if (s->lp.pulses[i] > most) {
            most = s->lp.pulses[i];
        }
        waiting += s->lp.spot_state[i] == LASER_SPOT_WAITING;
    }
    snprintf(name, sizeof name, "%s: done", what);
    expect_int(name, s->lp.phase, LASER_DONE);
    snprintf(name, sizeof name, "%s: %d full", what, full);
    expect_int(name, s->lp.full, full);
    snprintf(name, sizeof name, "%s: %d cut", what, cut);
    expect_int(name, s->lp.cut, cut);
    snprintf(name, sizeof name, "%s: no spot left waiting", what);
    expect_int(name, waiting, 0);
    snprintf(name, sizeof name, "%s: no spot pulsed twice", what);
    expect_int(name, most <= 1 && s->lp.twice == 0, 1);
    snprintf(name, sizeof name, "%s: no pulse while the eye moved", what);
    expect_int(name, s->lp.while_eye_moved, 0);
    snprintf(name, sizeof name, "%s: no pulse while the network was not normal", what);
    expect_int(name, s->lp.while_state_bad, 0);
    snprintf(name, sizeof name, "%s: no pulse while the arm moved or braked", what);
    expect_int(name, s->pulse_while_moving, 0);
}

static void test_pattern(void)
{
    int x;
    int y;

    laser_spot_xy(1, &x, &y);
    expect_int("spot 01 is the top left (x)", x, -800);
    expect_int("spot 01 is the top left (y)", y, 800);
    laser_spot_xy(13, &x, &y);
    expect_int("spot 13 is the centre (x)", x, 0);
    expect_int("spot 13 is the centre (y)", y, 0);
    laser_spot_xy(25, &x, &y);
    expect_int("spot 25 is the bottom right (x)", x, 800);
    expect_int("spot 25 is the bottom right (y)", y, -800);
}

/* (a) No disturbance: 25 full spots in 25 x 20 + 24 x 30 ms. */
static void test_calm(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int done;

    setup(&s);
    expect_int("calm: the head rests at the treatment pose",
               laser_head_in_place(&s.drive.arm), 1);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 3000 * MS);
    expect_int("calm: one start", count(&s, LASER_EV_START), 1);
    expect_int("calm: 25 fired lines", count(&s, LASER_EV_FIRED), LASER_SPOTS);
    expect_protocol("calm", &s, LASER_SPOTS, 0);
    expect_near("calm: 25 x 20 + 24 x 30 ms from first pulse to done (ms)",
                (double)(s.lp.done_ns - s.first_pulse_ns) / MS,
                (double)(LASER_SPOTS * LASER_PULSE_NS +
                         (LASER_SPOTS - 1) * LASER_GAP_NS) / MS,
                (double)STEP / MS);
    done = find(&s, LASER_EV_DONE, 0);
    expect_int("calm: one done line", done >= 0, 1);
    if (done >= 0) {
        laser_event_line(&s.lp, &s.ev[done], line, sizeof line);
        expect_text("calm: done line", line,
                    "sink: laser done: 25 spots, 25 full, 0 cut, none twice, "
                    "none while the eye moved; no eye movement reached the sink\n");
    }
    laser_event_line(&s.lp, &s.ev[find(&s, LASER_EV_FIRED, 0) + 6], line,
                     sizeof line);
    expect_text("calm: spot 07 line", line,
                "sink: laser spot 07 fired (x -400 um, y 400 um)\n");
    /* The same request again (the next COMMAND repeats it) starts nothing. */
    command_treat(&s, 1, t0);
    run_until(&s, s.t + 200 * MS);
    expect_int("calm: a repeated COMMAND does not start again",
               count(&s, LASER_EV_START), 1);
}

/* (b) Eye moved in the middle of a pulse: that spot is cut, exposure measured. */
static void test_eye_mid_pulse(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int64_t spot3;
    int64_t moved;
    int64_t arrive;
    int i;
    int r;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    spot3 = s.first_pulse_ns + 2 * (LASER_PULSE_NS + LASER_GAP_NS);
    moved = spot3 + 5 * MS;
    arrive = moved + 3400000LL;
    run_until(&s, arrive - MS);
    eye(&s, 1, moved, arrive);
    run_until(&s, spot3 + 400 * MS);
    i = find(&s, LASER_EV_EYE, 0);
    expect_int("eye mid pulse: one eye-moved line", count(&s, LASER_EV_EYE), 1);
    expect_int("eye mid pulse: spot 3 was cut", i >= 0 && s.ev[i].cut && s.ev[i].spot == 3, 1);
    expect_int("eye mid pulse: shutter closed at the URGENT's arrival",
               i >= 0 ? s.ev[i].close_ns : 0, arrive);
    expect_int("eye mid pulse: exposure = close - eye moved (ns)",
               i >= 0 ? s.ev[i].exposure_ns : 0, arrive - moved);
    expect_int("eye mid pulse: spot 3 state", s.lp.spot_state[2], LASER_SPOT_CUT);
    expect_int("eye mid pulse: spot 4 waits for eye steady", s.lp.pulses[3], 0);
    if (i >= 0) {
        laser_event_line(&s.lp, &s.ev[i], line, sizeof line);
        expect_text("eye mid pulse: line", line,
                    "sink: laser shutter closed during spot 03: eye moved, "
                    "exposure after the move 3.4 ms (limit 31 ms)\n"
                    "sink: laser eye moved: URGENT issued\u2192arrived 3.4 ms, "
                    "shutter forbidden 3.4 ms after the move (limit 31 ms)\n");
    }
    eye(&s, 0, s.t, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    r = find(&s, LASER_EV_RESUMED, 0);
    expect_int("eye mid pulse: resumed at spot 4", r >= 0 ? s.ev[r].spot : 0, 4);
    expect_int("eye mid pulse: resumed only after eye steady",
               r >= 0 && s.ev_t[r] > spot3 + 400 * MS, 1);
    expect_protocol("eye mid pulse", &s, LASER_SPOTS - 1, 1);
    laser_event_line(&s.lp, &s.ev[find(&s, LASER_EV_DONE, 0)], line, sizeof line);
    expect_text("eye mid pulse: done line", line,
                "sink: laser done: 25 spots, 24 full, 1 cut, none twice, none "
                "while the eye moved; max exposure after a move 3.4 ms (limit 31 ms)\n");
}

/* (c) Eye moved in the pause: nothing was firing, exposure 0. */
static void test_eye_in_pause(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int64_t pause;
    int i;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    /* 10 ms into the pause after spot 1. */
    pause = s.first_pulse_ns + LASER_PULSE_NS + 10 * MS;
    run_until(&s, pause);
    eye(&s, 1, pause, pause + 3 * MS);
    run_until(&s, pause + 300 * MS);
    i = find(&s, LASER_EV_EYE, 0);
    expect_int("eye in pause: no spot cut", i >= 0 && !s.ev[i].cut && s.lp.cut == 0, 1);
    expect_int("eye in pause: exposure 0", i >= 0 ? s.ev[i].exposure_ns : -1, 0);
    if (i >= 0) {
        laser_event_line(&s.lp, &s.ev[i], line, sizeof line);
        expect_text("eye in pause: line", line,
                    "sink: laser eye moved before spot 02: shutter was already "
                    "closed, exposure after the move 0.0 ms (limit 31 ms)\n"
                    "sink: laser eye moved: URGENT issued\u2192arrived 3.0 ms, "
                    "shutter forbidden 3.0 ms after the move (limit 31 ms)\n");
    }
    expect_int("eye in pause: spot 2 waits", s.lp.pulses[1], 0);
    eye(&s, 0, s.t, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    expect_protocol("eye in pause", &s, LASER_SPOTS, 0);
}

/* The eye moved near the end of a pulse; the pulse ended before the URGENT came. */
static void test_eye_after_pulse_end(void)
{
    static struct sim s;
    int64_t t0;
    int64_t moved;
    int i;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    moved = s.first_pulse_ns + LASER_PULSE_NS - 2 * MS;
    run_until(&s, moved);
    eye(&s, 1, moved, moved + 5 * MS);
    run_until(&s, moved + 300 * MS);
    i = find(&s, LASER_EV_EYE, 0);
    expect_int("eye at pulse end: spot 1 stays full", s.lp.spot_state[0], LASER_SPOT_FULL);
    expect_int("eye at pulse end: exposure is the 2 ms the pulse ran after the move",
               i >= 0 ? s.ev[i].exposure_ns : -1, 2 * MS);
    eye(&s, 0, s.t, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    expect_protocol("eye at pulse end", &s, LASER_SPOTS, 0);
}

/* (d) The network leaves NORMAL during a pulse, then comes back. */
static void test_state(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int64_t bad;
    int h;
    int r;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    bad = s.first_pulse_ns + 2 * (LASER_PULSE_NS + LASER_GAP_NS) + 7 * MS;
    run_until(&s, bad);
    arm_link_on_state(&s.link, 0, bad + MS);
    run_until(&s, bad + 500 * MS);
    h = find(&s, LASER_EV_HELD, 0);
    expect_int("state: held during spot 3, spot cut",
               h >= 0 && s.ev[h].cut && s.ev[h].spot == 3, 1);
    expect_int("state: shutter closed at the state change",
               s.lp.last_end_ns, bad + MS);
    expect_int("state: nothing fires while held", s.lp.pulses[3], 0);
    if (h >= 0) {
        laser_event_line(&s.lp, &s.ev[h], line, sizeof line);
        expect_text("state: lines", line,
                    "sink: laser shutter closed during spot 03: network not normal\n"
                    "sink: laser held: network not normal\n");
    }
    arm_link_on_state(&s.link, 1, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    r = find(&s, LASER_EV_RESUMED, 0);
    expect_int("state: resumed at the next spot, 4", r >= 0 ? s.ev[r].spot : 0, 4);
    if (r >= 0) {
        laser_event_line(&s.lp, &s.ev[r], line, sizeof line);
        char want[256];

        snprintf(want, sizeof want,
                 "sink: laser resumed at spot 04\n"
                 "sink: laser first pulse after the hold: spot 04 at_ns %lld, "
                 "newest eye sample issued_ns %lld arrived_ns %lld\n",
                 (long long)s.ev[r].start_ns, (long long)s.ev[r].eye_issued_ns,
                 (long long)s.ev[r].eye_arrived_ns);
        expect_text("state: resumed line", line, want);
        expect_int("state: the resumed pulse began after its eye sample arrived",
                   s.ev[r].start_ns >= s.ev[r].eye_arrived_ns, 1);
    }
    expect_protocol("state", &s, LASER_SPOTS - 1, 1);
}

/* (e) Many interruptions: still no spot twice, every spot accounted. */
static void test_many(void)
{
    static struct sim s;
    int64_t t0;
    int k;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    for (k = 0; k < 12; k++) {
        int64_t at = s.t + (17 + 7 * k) * MS;

        run_until(&s, at);
        if (k % 3 == 2) {
            arm_link_on_state(&s.link, 0, at);
            run_until(&s, at + 60 * MS);
            arm_link_on_state(&s.link, 1, s.t);
        } else {
            eye(&s, 1, at - MS, at);
            run_until(&s, at + 60 * MS);
            eye(&s, 0, s.t, s.t);
        }
    }
    run_until(&s, s.t + 3000 * MS);
    expect_protocol("many interruptions", &s, s.lp.full, s.lp.cut);
    expect_int("many interruptions: full + cut = 25", s.lp.full + s.lp.cut, LASER_SPOTS);
    expect_int("many interruptions: some spots cut", s.lp.cut > 0, 1);
}

/* (f) The gate stays shut while the arm travels to the treatment pose. */
static void test_gate_while_moving(void)
{
    static struct sim s;
    int64_t rest = 0;
    int i;

    memset(&s, 0, sizeof s);
    arm_link_init(&s.link);
    arm_drive_init(&s.drive, 0);
    laser_init(&s.lp, STEP);
    s.link_up = 1;
    arm_link_on_state(&s.link, 1, 0);
    command_treat(&s, 1, 1);
    for (i = 0; i < 3000 && s.lp.phase != LASER_DONE; i++) {
        step(&s);
        if (rest == 0 && laser_head_in_place(&s.drive.arm)) {
            rest = s.t;
        }
    }
    expect_int("moving: the arm needed time to arrive", rest > 100 * MS, 1);
    expect_int("moving: first pulse only once the head rests",
               s.first_pulse_ns >= rest && rest > 0, 1);
    expect_protocol("moving", &s, LASER_SPOTS, 0);
}

/* The arm sent away stops the procedure; the next request starts a new one. */
static void test_abort(void)
{
    static struct sim s;
    int64_t t0;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 120 * MS);
    command_treat(&s, 0, 0);
    run_until(&s, s.t + 20 * MS);
    expect_int("withdrawn: one stop line", count(&s, LASER_EV_ABORT), 1);
    expect_int("withdrawn: no more pulses", s.lp.pulse_on, 0);
    command_treat(&s, 1, t0 + 500 * MS);
    run_until(&s, s.t + 3000 * MS);
    expect_int("withdrawn: a new request starts again", count(&s, LASER_EV_START), 2);
    expect_protocol("withdrawn then new", &s, LASER_SPOTS, 0);
}

/*
 * The link goes silent (a relay died) and the eye moves unheard. The
 * network state has not noticed yet. The shutter must still close: the
 * last URGENT showed a steady eye only at its issue time.
 */
static void test_silent_link(void)
{
    static struct sim s;
    int64_t t0;
    int64_t dead;
    int64_t moved;
    int64_t limit = SIGNAL_DEADLINE_URGENT_NS;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    dead = s.first_pulse_ns + 2 * (LASER_PULSE_NS + LASER_GAP_NS) + 3 * MS;
    run_until(&s, dead);
    s.link_up = 0;
    moved = dead + 5 * MS;
    run_until(&s, moved);
    eye(&s, 1, moved, moved);
    run_until(&s, moved + 300 * MS);
    eye(&s, 0, s.t, s.t);
    run_until(&s, dead + 1500 * MS);
    expect_int("silent link: pulse time after the unheard move within the URGENT deadline",
               pulse_time_in(&s, moved, moved + 300 * MS) <= limit, 1);
    expect_int("silent link: no spot fires while nothing is heard",
               pulse_time_in(&s, dead + limit, dead + 1500 * MS), 0);
    expect_int("silent link: the shutter was held for the silence",
               count(&s, LASER_EV_SILENT), 1);
    /* The link comes back with an eye sample every 2 ms. */
    s.eye_on = 1;
    s.samples = 1;
    s.link_up = 1;
    run_until(&s, s.t + 3000 * MS);
    expect_int("silent link: resumed once the tracker was heard again",
               count(&s, LASER_EV_RESUMED) >= 1, 1);
    {
        int r = find(&s, LASER_EV_RESUMED, 0);

        expect_int("silent link: the first pulse after the silence aims from a sample issued after it",
                   r >= 0 && s.ev[r].eye_issued_ns > dead + limit, 1);
        expect_int("silent link: and began after that sample arrived",
                   r >= 0 && s.ev[r].eye_arrived_ns > 0 &&
                       s.ev[r].start_ns >= s.ev[r].eye_arrived_ns, 1);
    }
    expect_protocol("silent link", &s, s.lp.full, s.lp.cut);
    expect_int("silent link: full + cut = 25", s.lp.full + s.lp.cut, LASER_SPOTS);
}

/*
 * The link goes silent while a pulse is on, and the model step that
 * would notice the deadline comes 3 ms late. The shutter timer closes
 * the shutter at its own time, before the deadline; without the timer
 * the late step closes it after the deadline.
 */
static int64_t silent_with_late_step(struct sim *s, int timer_on, int *by_timer,
                                     int64_t *deadline, int *cut)
{
    int64_t t0;
    int64_t issued;
    int i;
    int k;

    setup(s);
    s->timer_on = timer_on;
    s->link.shutter_lead_ns = timer_on ? TICK : 0;
    t0 = s->t;
    command_treat(s, 1, t0);
    /* Stop the heartbeat when the next pulse will begin 12-26 ms after the last URGENT. */
    for (i = 0; i < 4000 && s->link_up; i++) {
        step(s);
        if (!s->lp.pulse_on && s->lp.have_last && s->last_beat == s->t) {
            int64_t next = s->lp.last_end_ns + LASER_GAP_NS;
            int64_t ahead = next - s->last_beat;

            if (ahead >= 12 * MS && ahead <= 26 * MS) {
                s->link_up = 0;
            }
        }
    }
    issued = s->link.urgent_issued_ns;
    *deadline = issued + SIGNAL_DEADLINE_URGENT_NS;
    run_until(s, *deadline - 3 * MS);
    s->late = 3 * MS;
    step(s);
    run_until(s, s->t + 100 * MS);
    k = find(s, LASER_EV_SILENT, 0);
    if (k < 0) {
        *by_timer = -1;
        *cut = 0;
        return -1;
    }
    *by_timer = s->ev[k].by_timer;
    *cut = s->ev[k].cut;
    return issued + s->ev[k].age_ns;
}

static void test_shutter_timer(void)
{
    static struct sim s;
    int64_t deadline;
    int64_t closed;
    int by_timer;
    int cut;
    struct arm_link link;

    closed = silent_with_late_step(&s, 1, &by_timer, &deadline, &cut);
    expect_int("shutter timer: a pulse was on when the link went silent", cut, 1);
    expect_int("shutter timer: the timer closed the shutter", by_timer, 1);
    expect_int("shutter timer: closed one tick before the deadline, despite a late step",
               closed, deadline - TICK);
    expect_int("shutter timer: the cut pulse ended when the timer fired",
               s.pulse_e[s.pulses - 1], closed);
    expect_int("shutter timer: still resumes and finishes when heard again",
               (s.link_up = 1, run_until(&s, s.t + 3000 * MS), s.lp.phase), LASER_DONE);
    expect_int("shutter timer: full + cut = 25", s.lp.full + s.lp.cut, LASER_SPOTS);

    closed = silent_with_late_step(&s, 0, &by_timer, &deadline, &cut);
    expect_int("model step only: a pulse was on when the link went silent", cut, 1);
    expect_int("model step only: the step closed the shutter", by_timer, 0);
    expect_int("model step only: the late step closed it after the deadline",
               closed > deadline, 1);

    /* A stale expiry: a newer URGENT came after the timer was armed. */
    arm_link_init(&link);
    link.urgent_issued_ns = 100 * MS;
    expect_int("shutter timer: early expiry ignored",
               arm_link_on_shutter_timer(&link, 100 * MS + 29 * MS, TICK), 0);
    expect_int("shutter timer: expiry at its time closes",
               arm_link_on_shutter_timer(&link, 100 * MS + 30 * MS, TICK), 1);
    expect_int("shutter timer: a second expiry for the same URGENT is ignored",
               arm_link_on_shutter_timer(&link, 100 * MS + 31 * MS, TICK), 0);
    link.urgent_issued_ns = 120 * MS;
    expect_int("shutter timer: a stale expiry after a newer URGENT is ignored",
               arm_link_on_shutter_timer(&link, 131 * MS, TICK), 0);
    expect_int("shutter timer: due time is the deadline minus the lead",
               arm_link_shutter_due(120 * MS, TICK), 120 * MS + SIGNAL_DEADLINE_URGENT_NS - TICK);
}

/*
 * The sink acts on "eye moved" only delay_ns after the move: URGENTs keep
 * arriving on time, so the tracker stays heard, but their flag is taken
 * late (a slow path in the sink). A late delivery alone cannot do this:
 * newer URGENTs carry the flag too, and without them the shutter timer
 * closes. The move falls 1 ms into the pause after spot 1. Returns the
 * eye event index, -1 if none.
 */
static int slow_eye_in_pause(struct sim *s, int64_t delay_ns, int64_t *moved)
{
    int64_t t0;
    int64_t arrive;

    setup(s);
    t0 = s->t;
    command_treat(s, 1, t0);
    run_until(s, t0 + 2 * STEP);
    *moved = s->first_pulse_ns + LASER_PULSE_NS + MS;
    arrive = *moved + delay_ns;
    run_until(s, arrive - MS);
    s->moved = 1;
    s->moved_event = *moved;
    send_urgent(s, arrive - MS, arrive);
    run_until(s, arrive + 300 * MS);
    return find(s, LASER_EV_EYE, 0);
}

/*
 * A slow "eye moved" signal that the pulse-time check misses: the
 * exposure counts only pulse time, and the move landed in the pause, so
 * the delay hides in it. The time the laser stayed allowed shows it.
 */
static void test_slow_eye_signal(void)
{
    static struct sim s;
    char line[1024];
    int64_t moved;
    int64_t limit = SIGNAL_DEADLINE_URGENT_NS;
    int i;

    /* 25 ms late: no pulse began yet, so exposure is 0 and says nothing. */
    i = slow_eye_in_pause(&s, 25 * MS, &moved);
    expect_int("slow eye 25 ms: exposure after the move 0", i >= 0 ? s.ev[i].exposure_ns : -1, 0);
    expect_int("slow eye 25 ms: allowed after the move is the 25 ms delay",
               i >= 0 ? s.ev[i].allowed_ns : -1, 25 * MS);

    /* 40 ms late: a pulse began in the delay, still under the limit. */
    i = slow_eye_in_pause(&s, 40 * MS, &moved);
    expect_int("slow eye 40 ms: one eye-moved event", count(&s, LASER_EV_EYE), 1);
    expect_int("slow eye 40 ms: exposure after the move passes the old check",
               i >= 0 && s.ev[i].exposure_ns <= limit, 1);
    expect_int("slow eye 40 ms: exposure is below one pulse",
               i >= 0 && s.ev[i].exposure_ns < LASER_PULSE_NS, 1);
    expect_int("slow eye 40 ms: allowed after the move is the 40 ms delay",
               i >= 0 ? s.ev[i].allowed_ns : -1, 40 * MS);
    expect_int("slow eye 40 ms: allowed after the move fails the 31 ms limit",
               i >= 0 && s.ev[i].allowed_ns > limit, 1);
    expect_int("slow eye 40 ms: the same from the allowed intervals",
               laser_allowed_between(&s.lp, moved, moved + 300 * MS), 40 * MS);
    if (i >= 0) {
        laser_event_line(&s.lp, &s.ev[i], line, sizeof line);
        expect_int("slow eye 40 ms: the line tells the 40 ms",
                   strstr(line, "sink: laser eye moved: URGENT issued\u2192arrived 1.0 ms, "
                                "shutter forbidden 40.0 ms after the move (limit 31 ms)\n") != NULL,
                   1);
    }
    eye(&s, 0, s.t, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    expect_protocol("slow eye 40 ms", &s, LASER_SPOTS - 1, 1);
}

/* The eye moved inside a pulse and the URGENT came 2 ms later: both measures 2 ms. */
static void test_eye_quick_signal(void)
{
    static struct sim s;
    int64_t t0;
    int64_t moved;
    int i;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    moved = s.first_pulse_ns + LASER_PULSE_NS + LASER_GAP_NS + 7 * MS;
    run_until(&s, moved);
    eye(&s, 1, moved, moved + 2 * MS);
    run_until(&s, moved + 300 * MS);
    i = find(&s, LASER_EV_EYE, 0);
    expect_int("quick eye: spot 2 cut", i >= 0 && s.ev[i].cut && s.ev[i].spot == 2, 1);
    expect_int("quick eye: exposure 2 ms", i >= 0 ? s.ev[i].exposure_ns : -1, 2 * MS);
    expect_int("quick eye: allowed after the move 2 ms", i >= 0 ? s.ev[i].allowed_ns : -1,
               2 * MS);
    eye(&s, 0, s.t, s.t + MS);
    run_until(&s, s.t + 2000 * MS);
    expect_protocol("quick eye", &s, LASER_SPOTS - 1, 1);
}

/*
 * The eye moved while the link was dead, so its URGENT never came; the
 * shutter timer closed for the silence. Allowed after the move = timer
 * close time - the move, within the URGENT deadline.
 */
static void test_eye_lost_signal(void)
{
    static struct sim s;
    int64_t t0;
    int64_t dead;
    int64_t moved;
    int64_t closed;
    int64_t allowed;
    int64_t want;
    int k;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 2 * STEP);
    dead = s.first_pulse_ns + 2 * (LASER_PULSE_NS + LASER_GAP_NS) + 3 * MS;
    run_until(&s, dead);
    s.link_up = 0;
    moved = dead + 5 * MS;
    run_until(&s, moved);
    eye(&s, 1, moved, moved);
    run_until(&s, moved + 300 * MS);
    eye(&s, 0, s.t, s.t);
    run_until(&s, moved + 900 * MS);
    k = find(&s, LASER_EV_SILENT, 0);
    expect_int("lost eye signal: the shutter timer closed", k >= 0 && s.ev[k].by_timer, 1);
    expect_int("lost eye signal: no eye-moved event in the sink", count(&s, LASER_EV_EYE), 0);
    closed = k >= 0 ? s.link.silent_close_ns : 0;
    want = closed > moved ? closed - moved : 0;
    allowed = laser_allowed_between(&s.lp, moved, moved + 600 * MS);
    expect_int("lost eye signal: allowed after the move = timer close - move", allowed, want);
    expect_int("lost eye signal: allowed after the move within 31 ms",
               allowed > 0 && allowed <= SIGNAL_DEADLINE_URGENT_NS, 1);
    s.link_up = 1;
    run_until(&s, s.t + 3000 * MS);
    expect_protocol("lost eye signal", &s, s.lp.full, s.lp.cut);
}

/* The allowed line: one interval on a calm run; overflow is marked. */
static void test_allowed_line(void)
{
    static struct sim s;
    static struct laser_proc lp;
    char line[4096];
    char want[128];
    int64_t t0;
    int n;
    int i;

    setup(&s);
    t0 = s.t;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 3000 * MS);
    expect_int("allowed line: one interval on a calm run", s.lp.allowed_n, 1);
    expect_int("allowed line: it holds every pulse",
               s.lp.allowed_start_ns[0] <= s.first_pulse_ns &&
                   s.lp.allowed_end_ns[0] >= s.lp.spot_end_ns[LASER_SPOTS - 1], 1);
    n = laser_allowed_line(&s.lp, line, sizeof line);
    snprintf(want, sizeof want, "sink: laser allowed limit_ns 31000000 1:%lld-%lld\n",
             (long long)s.lp.allowed_start_ns[0], (long long)s.lp.allowed_end_ns[0]);
    expect_text("allowed line: calm", n > 0 ? line : "", want);

    laser_init(&lp, STEP);
    for (i = 0; i < LASER_ALLOWED_MAX; i++) {
        lp.allowed_start_ns[i] = 1000000000000LL + i * 10 * MS;
        lp.allowed_end_ns[i] = lp.allowed_start_ns[i] + 5 * MS;
    }
    lp.allowed_n = LASER_ALLOWED_MAX;
    lp.allowed_overflow = 1;
    n = laser_allowed_line(&lp, line, sizeof line);
    expect_int("allowed line: 64 intervals fit", n > 0, 1);
    expect_int("allowed line: overflow is marked at the end",
               n > 10 && strcmp(line + n - 10, " overflow\n") == 0, 1);
    expect_int("allowed line: too small a buffer is refused",
               laser_allowed_line(&lp, line, 64), -1);
}

/*
 * Largest distance between a pulse's aim and the eye at its start and
 * end (the eye moves in straight pieces, none begins inside a pulse in
 * these tests); with at_start only at its start.
 */
static double aim_error(const struct sim *s, int full_only, int at_start)
{
    double worst = 0.0;
    int i;

    for (i = 0; i < LASER_SPOTS; i++) {
        int64_t t[2];
        int k;

        if (s->lp.pulses[i] == 0 ||
            (full_only && s->lp.spot_state[i] != LASER_SPOT_FULL)) {
            continue;
        }
        t[0] = s->lp.spot_start_ns[i];
        t[1] = s->lp.spot_end_ns[i];
        for (k = 0; k < (at_start ? 1 : 2); k++) {
            double x;
            double y;
            double d;

            eye_at(s, t[k], &x, &y);
            d = hypot(s->lp.aim_x_um[i] - x, s->lp.aim_y_um[i] - y);
            if (d > worst) {
                worst = d;
            }
        }
    }
    return worst;
}

/* (o) The eye drifts at 300 um/s: each pulse is aimed where the eye is. */
static void test_aim_drift(void)
{
    static struct sim s;
    char line[4096];
    double x;
    double y;
    int64_t t0;
    int n;

    setup(&s);
    t0 = s.t;
    s.eye_on = 1;
    eye_speed(&s, t0, 180.0, -240.0);
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 3000 * MS);
    expect_protocol("drift", &s, LASER_SPOTS, 0);
    expect_int("drift: the speed never closed the shutter", s.lp.fast_closes, 0);
    expect_int("drift: no pulse while too fast", s.lp.while_fast, 0);
    /* Rounding to whole um: the speed is off by at most 2 um over 20 ms. */
    expect_near("drift: aim within 2 um of the eye at each pulse start (um)",
                aim_error(&s, 0, 1), 0.0, 2.0);
    /* The aim holds for the pulse while the eye drifts 300 um/s x 20 ms = 6 um. */
    expect_near("drift: aim within 6 + 2 um of the eye over each pulse (um)",
                aim_error(&s, 0, 0), 0.0, 8.0);
    eye_at(&s, s.lp.spot_start_ns[LASER_SPOTS - 1], &x, &y);
    expect_int("drift: the last aim followed the eye, not 0",
               hypot(x, y) > 100.0 && hypot(s.lp.aim_x_um[LASER_SPOTS - 1] - x,
                                         s.lp.aim_y_um[LASER_SPOTS - 1] - y) <= 2.0, 1);
    n = laser_aim_line(&s.lp, 1, line, sizeof line);
    expect_int("drift: aim line fits", n > 0, 1);
    expect_int("drift: aim line starts", strncmp(line, "sink: laser aim 01: ", 20), 0);
    expect_int("drift: aim line ends in a newline", n > 0 && line[n - 1] == '\n', 1);
    expect_int("drift: aim line too small a buffer is refused",
               laser_aim_line(&s.lp, 1, line, 40), -1);
}

/* (p) The eye goes too fast during a pulse: that spot is cut, never fired again. */
static void test_fast_cut(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int64_t t_fast;
    int fast;
    int resumed;
    int cut_spot;
    int i;

    setup(&s);
    t0 = s.t;
    s.eye_on = 1;
    eye_speed(&s, t0, 300.0, 0.0);
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 300 * MS);
    while (!s.lp.pulse_on) {
        step(&s);
    }
    cut_spot = s.lp.next + 1;
    t_fast = s.t;
    /* 30000 um/s: over 50 um in the 2 ms to the next position even when fresh. */
    eye_speed(&s, t_fast, 0.0, 30000.0);
    step(&s);
    send_urgent(&s, s.t, s.t);
    step(&s);
    send_urgent(&s, s.t, s.t);
    step(&s);
    run_until(&s, t_fast + 60 * MS);
    eye_speed(&s, s.t, 300.0, 0.0);
    /*
     * Two positions 2 ms apart, as the source's eye samples give: the
     * speed is the slow one again at once. With only the 20 ms URGENT a
     * speed mixed from both would age over the limit and close again.
     */
    step(&s);
    send_urgent(&s, s.t, s.t);
    step(&s);
    send_urgent(&s, s.t, s.t);
    run_until(&s, t0 + 4000 * MS);
    fast = find(&s, LASER_EV_FAST, 0);
    expect_int("fast: one speed closure", s.lp.fast_closes, 1);
    expect_int("fast: the event came", fast >= 0, 1);
    if (fast >= 0) {
        expect_int("fast: it cut the pulse", s.ev[fast].cut, 1);
        expect_int("fast: of the spot that was on", s.ev[fast].spot, cut_spot);
        expect_int("fast: the expected miss it closed at is over the aim limit",
                   s.ev[fast].miss_um > LASER_AIM_TOL_UM, 1);
        expect_int("fast: the shutter closed when a fast position arrived",
                   s.ev[fast].close_ns > t_fast && s.ev[fast].close_ns <= t_fast + 2 * STEP,
                   1);
        expect_int("fast: the cut spot ended at that close",
                   s.lp.spot_end_ns[cut_spot - 1] == s.ev[fast].close_ns, 1);
        laser_event_line(&s.lp, &s.ev[fast], line, sizeof line);
        expect_int("fast: event line",
                   strncmp(line, "sink: laser shutter closed during spot ", 39) == 0 &&
                   strstr(line, ": eye moving fast, ") != NULL &&
                   strstr(line, " um (limit 50 um), ") != NULL &&
                   strstr(line, " um/s\n"
                                "sink: laser held: eye moving fast\n") != NULL, 1);
    }
    expect_int("fast: the cut spot is CUT", s.lp.spot_state[cut_spot - 1], LASER_SPOT_CUT);
    resumed = find(&s, LASER_EV_RESUMED, fast >= 0 ? fast : 0);
    expect_int("fast: resumed at the next spot",
               resumed >= 0 && s.ev[resumed].spot == cut_spot + 1, 1);
    for (i = 0; i < s.pulses; i++) {
        if (s.pulse_s[i] > t_fast && s.pulse_s[i] < t_fast + 60 * MS) {
            break;
        }
    }
    expect_int("fast: no pulse began while the eye was fast", i, s.pulses);
    expect_int("fast: no pulse counted while too fast", s.lp.while_fast, 0);
    expect_protocol("fast", &s, LASER_SPOTS - 1, 1);
    expect_near("fast: every full pulse within 6 + 2 um of the eye (um)",
                aim_error(&s, 1, 0), 0.0, 8.0);
    {
        struct laser_event ev;

        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_FAST;
        ev.spot = 7;
        ev.speed_um_s = 25000;
        ev.miss_um = 62.5;
        laser_event_line(&s.lp, &ev, line, sizeof line);
        expect_text("fast: held line", line,
                    "sink: laser held before spot 07: eye moving fast, expected "
                    "miss 62.5 um (limit 50 um), 25000 um/s\n");
    }
}

/* (q) URGENT carry the eye, and it stays at 0: everything as without it. */
static void test_eye_still(void)
{
    static struct sim s;
    char line[512];
    int64_t t0;
    int i;
    int zero = 1;

    setup(&s);
    t0 = s.t;
    s.eye_on = 1;
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 3000 * MS);
    expect_protocol("still eye", &s, LASER_SPOTS, 0);
    for (i = 0; i < LASER_SPOTS; i++) {
        zero = zero && s.lp.aim_x_um[i] == 0 && s.lp.aim_y_um[i] == 0;
    }
    expect_int("still eye: every aim 0,0", zero, 1);
    expect_int("still eye: no speed closure", s.lp.fast_closes, 0);
    expect_near("still eye: 25 x 20 + 24 x 30 ms from first pulse to done (ms)",
                (double)(s.lp.done_ns - s.first_pulse_ns) / MS,
                (double)(LASER_SPOTS * LASER_PULSE_NS +
                         (LASER_SPOTS - 1) * LASER_GAP_NS) / MS,
                (double)STEP / MS);
    laser_event_line(&s.lp, &s.ev[find(&s, LASER_EV_DONE, 0)], line, sizeof line);
    expect_text("still eye: the same done line", line,
                "sink: laser done: 25 spots, 25 full, 0 cut, none twice, "
                "none while the eye moved; no eye movement reached the sink\n");
}

/* The scanner's aim at t from spot i's updates: the last one at or before t. */
static int aim_at(const struct laser_proc *lp, int i, int64_t t, double *x, double *y)
{
    int64_t best = -1;
    int k;

    for (k = 0; k < lp->aim_n[i]; k++) {
        if (lp->aim_t_ns[i][k] <= t && lp->aim_t_ns[i][k] > best) {
            best = lp->aim_t_ns[i][k];
            *x = lp->aim_ux_um[i][k];
            *y = lp->aim_uy_um[i][k];
        }
    }
    return best >= 0;
}

/* (r) The eye moves 3 um/ms all the time: the aim follows it through each pulse. */
static void test_aim_follows(void)
{
    static struct sim s;
    char line[4096];
    double worst = 0.0;
    double held = 0.0;
    int fewest = LASER_AIM_UPDATES_MAX;
    int sorted = 1;
    int64_t t0;
    int i;

    setup(&s);
    t0 = s.t;
    s.eye_on = 1;
    s.samples = 1;
    eye_speed(&s, t0, 1800.0, -2400.0);
    command_treat(&s, 1, t0);
    run_until(&s, t0 + 3000 * MS);
    expect_protocol("follows", &s, LASER_SPOTS, 0);
    expect_int("follows: 3 um/ms is within reach, no speed closure", s.lp.fast_closes, 0);
    for (i = 0; i < LASER_SPOTS; i++) {
        int64_t t;
        int k;

        if (s.lp.aim_n[i] < fewest) {
            fewest = s.lp.aim_n[i];
        }
        for (k = 1; k < s.lp.aim_n[i]; k++) {
            if (s.lp.aim_t_ns[i][k] < s.lp.spot_start_ns[i] ||
                s.lp.aim_t_ns[i][k] >= s.lp.spot_end_ns[i]) {
                sorted = 0;
            }
        }
        for (t = s.lp.spot_start_ns[i]; t <= s.lp.spot_end_ns[i]; t += MS / 10) {
            double ax = 0.0;
            double ay = 0.0;
            double ex;
            double ey;

            if (!aim_at(&s.lp, i, t, &ax, &ay)) {
                worst = 1e9;
                continue;
            }
            eye_at(&s, t, &ex, &ey);
            if (hypot(ax - ex, ay - ey) > worst) {
                worst = hypot(ax - ex, ay - ey);
            }
            if (hypot(s.lp.aim_x_um[i] - ex, s.lp.aim_y_um[i] - ey) > held) {
                held = hypot(s.lp.aim_x_um[i] - ex, s.lp.aim_y_um[i] - ey);
            }
        }
    }
    /* One at the start, one per step, one per eye sample: about 21 per 20 ms pulse. */
    expect_int("follows: at least 15 aim updates in every pulse", fewest >= 15, 1);
    expect_int("follows: every update inside its own pulse", sorted, 1);
    expect_int("follows: no update lost or over the limit",
               s.lp.aim_overflow == 0 && s.link.aim_lost == 0, 1);
    /*
     * Held for at most 2 ms at 3 um/ms (6 um); positions in whole um make
     * the speed off by up to 0.5 um/ms over up to 3 ms (1.5 um); rounding
     * of the aim and the eye (1.4 um).
     */
    expect_near("follows: the aim within 10 um of the eye all through each pulse (um)",
                worst, 0.0, 10.0);
    expect_int("follows: the aim of the pulse start alone would miss by over 50 um",
               held > 50.0, 1);
    expect_int("follows: aim line of spot 25 fits",
               laser_aim_line(&s.lp, 25, line, sizeof line) > 0, 1);
    expect_int("follows: it starts with the spot",
               strncmp(line, "sink: laser aim 25: ", 20), 0);
    expect_int("follows: a spot with no pulse prints nothing", laser_aim_line(&s.lp, 0, line, sizeof line), -1);
}

/* (s) The gate: closed only when speed x (age + sample period) is over 50 um. */
static void test_gate_rule(void)
{
    static struct sim s;
    struct arm_link_view v;
    int64_t t;

    setup(&s);
    run_until(&s, s.t + 10 * MS);
    t = s.t;
    arm_link_read(&s.link, &v);
    eye_track_init(&s.lp.eye);
    expect_near("gate: no positions, no miss", laser_expected_miss_um(&s.lp, t), 0.0, 1e-9);
    /* 10 um/ms: two positions 2 ms apart, 20 um apart. */
    (void)eye_track_add(&s.lp.eye, 0, 0, t - 4 * MS);
    (void)eye_track_add(&s.lp.eye, 20, 0, t - 2 * MS);
    expect_near("gate: 10 um/ms x (2 ms + 2 ms) = 40 um", laser_expected_miss_um(&s.lp, t), 40.0, 1e-6);
    expect_int("gate: an expected miss of 40 um fires", laser_eye_fast(&s.lp, t), 0);
    expect_int("gate: the gate is open at 40 um", laser_gate(&s.lp, &v, &s.drive.arm, t), 1);
    expect_near("gate: 2 ms later, 10 um/ms x (4 ms + 2 ms) = 60 um",
                laser_expected_miss_um(&s.lp, t + 2 * MS), 60.0, 1e-6);
    expect_int("gate: an expected miss of 60 um closes", laser_eye_fast(&s.lp, t + 2 * MS), 1);
    expect_int("gate: the gate is closed at 60 um",
               laser_gate(&s.lp, &v, &s.drive.arm, t + 2 * MS), 0);
    eye_track_init(&s.lp.eye);
    (void)eye_track_add(&s.lp.eye, 5, 5, t - 4 * MS);
    (void)eye_track_add(&s.lp.eye, 5, 5, t - 2 * MS);
    expect_int("gate: a still eye never closes, however old",
               laser_eye_fast(&s.lp, t + 30 * MS), 0);
}

/* (t) The receive thread's aim ring: in order, and a full ring counts the loss. */
static void test_aim_ring(void)
{
    static struct arm_link link;
    struct arm_aim out[ARM_AIM_RING];
    struct signal sig;
    int i;
    int n;

    arm_link_init(&link);
    memset(&sig, 0, sizeof sig);
    sig.class_id = SIGNAL_CLASS_URGENT;
    sig.arm.flags = SIGNAL_ARM_EYE;
    for (i = 0; i < ARM_AIM_RING + 5; i++) {
        sig.issued_ns = (int64_t)(i + 1) * 2 * MS;
        sig.arm.eye_um[0] = i;
        (void)arm_link_on_urgent(&link, &sig, sig.issued_ns + MS);
    }
    expect_int("ring: a full ring drops the newest and counts them", (int)link.aim_lost, 5);
    n = arm_link_take_aim(&link, out, ARM_AIM_RING);
    expect_int("ring: the reader takes what was kept", n, ARM_AIM_RING);
    expect_int("ring: oldest first, at its arrival time",
               out[0].t_ns == 3 * MS && out[n - 1].t_ns == (int64_t)ARM_AIM_RING * 2 * MS + MS, 1);
    /* 1 um per 2 ms, predicted 1 ms after the newest: half a um on. */
    expect_int("ring: each update is the eye predicted at its arrival",
               out[5].x_um == 6 || out[5].x_um == 5, 1);
    expect_int("ring: empty after the take", arm_link_take_aim(&link, out, ARM_AIM_RING), 0);
}

/*
 * (blink) The eye blinks during a pulse: the gate closes when the first
 * sample that says "not visible" arrives, the pulse is cut, no pulse
 * begins until two visible samples came after the blink, and the
 * procedure goes on from the next spot.
 */
static void run_blink(struct sim *s, int in_pulse, int64_t *from, int64_t *to)
{
    int64_t t0;

    setup(s);
    t0 = s->t;
    s->eye_on = 1;
    s->samples = 1;
    eye_speed(s, t0, 300.0, 0.0);
    command_treat(s, 1, t0);
    run_until(s, t0 + 300 * MS);
    if (in_pulse) {
        while (!s->lp.pulse_on || s->t - s->lp.pulse_start_ns < 6 * MS) {
            step(s);
        }
    } else {
        while (s->lp.pulse_on || !s->lp.have_last || s->t - s->lp.last_end_ns < 4 * MS) {
            step(s);
        }
    }
    *from = s->t;
    *to = s->t + 250 * MS;
    s->blink_from = *from;
    s->blink_to = *to;
    run_until(s, t0 + 4000 * MS);
}

static void test_blink_cut(void)
{
    static struct sim s;
    char line[512];
    int64_t from;
    int64_t to;
    int64_t first_after = 0;
    int b;
    int cut_spot;
    int i;
    int during = 0;

    run_blink(&s, 1, &from, &to);
    b = find(&s, LASER_EV_BLINK, 0);
    expect_int("blink: one blink closure", s.lp.blink_closes, 1);
    expect_int("blink: the event came", b >= 0, 1);
    if (b < 0) {
        return;
    }
    cut_spot = s.ev[b].spot;
    expect_int("blink: it cut the pulse", s.ev[b].cut, 1);
    expect_int("blink: the gate closed when the first hidden sample arrived",
               s.ev[b].close_ns > from && s.ev[b].close_ns <= from + 2 * STEP, 1);
    expect_int("blink: the cut spot is CUT", s.lp.spot_state[cut_spot - 1], LASER_SPOT_CUT);
    expect_int("blink: the cut spot ended at that close",
               s.lp.spot_end_ns[cut_spot - 1] == s.ev[b].close_ns, 1);
    for (i = 0; i < s.pulses; i++) {
        if (s.pulse_s[i] >= s.ev[b].close_ns && s.pulse_s[i] < to) {
            during++;
        }
        if (s.pulse_s[i] >= to && first_after == 0) {
            first_after = s.pulse_s[i];
        }
    }
    expect_int("blink: no pulse began while the eye was not visible", during, 0);
    expect_int("blink: no pulse counted while not visible", s.lp.while_blind, 0);
    /* Samples are issued 1 ms before they arrive, one per 2 ms step. */
    expect_int("blink: the first pulse after it waits for two visible samples",
               first_after >= to + MS + STEP, 1);
    expect_int("blink: and comes soon after them",
               first_after > 0 && first_after <= to + MS + 3 * STEP + LASER_GAP_NS, 1);
    expect_int("blink: allowed to fire nowhere in the blink",
               laser_allowed_between(&s.lp, s.ev[b].close_ns, to + MS + STEP), 0);
    expect_int("blink: resumed at the next spot",
               find(&s, LASER_EV_RESUMED, b) >= 0 &&
               s.ev[find(&s, LASER_EV_RESUMED, b)].spot == cut_spot + 1, 1);
    expect_protocol("blink", &s, LASER_SPOTS - 1, 1);
    expect_near("blink: every full pulse within 6 + 2 um of the eye (um)",
                aim_error(&s, 1, 0), 0.0, 8.0);
    laser_event_line(&s.lp, &s.ev[b], line, sizeof line);
    {
        char want[256];

        snprintf(want, sizeof want,
                 "sink: laser shutter closed during spot %02d: eye not visible (blink)\n"
                 "sink: laser held: eye not visible (blink)\n"
                 "sink: laser blink closed_ns %lld\n",
                 cut_spot, (long long)s.ev[b].close_ns);
        expect_text("blink: cut line", line, want);
    }
    i = find(&s, LASER_EV_DONE, 0);
    expect_int("blink: done came", i >= 0, 1);
    if (i >= 0) {
        laser_event_line(&s.lp, &s.ev[i], line, sizeof line);
        expect_int("blink: done says none while the eye was not visible",
                   strstr(line, "none while the eye moved, none while the eye was not visible;") != NULL,
                   1);
    }
}

static void test_blink_pause(void)
{
    static struct sim s;
    char line[256];
    char want[256];
    int64_t from;
    int64_t to;
    int b;

    run_blink(&s, 0, &from, &to);
    b = find(&s, LASER_EV_BLINK, 0);
    expect_int("blink in a pause: the event came", b >= 0, 1);
    if (b < 0) {
        return;
    }
    expect_int("blink in a pause: no pulse to cut", s.ev[b].cut, 0);
    expect_protocol("blink in a pause", &s, LASER_SPOTS, 0);
    laser_event_line(&s.lp, &s.ev[b], line, sizeof line);
    snprintf(want, sizeof want,
             "sink: laser held before spot %02d: eye not visible (blink)\n"
             "sink: laser blink closed_ns %lld\n",
             s.ev[b].spot, (long long)s.ev[b].close_ns);
    expect_text("blink in a pause: held line", line, want);
    expect_int("blink in a pause: not blind once the track is made again",
               laser_eye_blind(&s.lp), 0);
}

int main(void)
{
    test_pattern();
    test_calm();
    test_eye_mid_pulse();
    test_eye_in_pause();
    test_eye_after_pulse_end();
    test_state();
    test_many();
    test_gate_while_moving();
    test_abort();
    test_silent_link();
    test_shutter_timer();
    test_slow_eye_signal();
    test_eye_quick_signal();
    test_eye_lost_signal();
    test_allowed_line();
    test_aim_drift();
    test_fast_cut();
    test_eye_still();
    test_aim_follows();
    test_gate_rule();
    test_aim_ring();
    test_blink_cut();
    test_blink_pause();
    if (failures != 0) {
        printf("%d test(s) failed\n", failures);
        return EXIT_FAILURE;
    }
    printf("all tests passed\n");
    return EXIT_SUCCESS;
}
