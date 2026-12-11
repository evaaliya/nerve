#ifndef EYE_MODEL_H
#define EYE_MODEL_H

/*
 * The simulated eye in source: where the retina is, in um on the retina
 * (x right, y up), as an offset from where it was at "laser start".
 * The sum of:
 *  - a slow drift at a constant speed and direction from "laser start"
 *    ("eye drift");
 *  - one large saccade that "eye moved" begins ("eye jump" sets its
 *    vector), EYE_JUMP_NS long with a smooth profile;
 *  - with "eye shake <seed>", from that command on: a tremor, a drift
 *    that wanders (a new random direction now and then) and
 *    microsaccades all the time. Every number of the shake comes from
 *    the seed, so a run can be computed again outside the source;
 *  - blinks: while the lid is down the eye goes on moving by the same
 *    formulas, but the tracker cannot see it (eye_model_visible).
 * A saccade of length L and duration D moves L * (1 - cos(pi s / D)) / 2
 * at s = 0..D, so its top speed is pi L / (2 D), at its middle.
 * No QNX headers and no clock: the caller passes the time.
 */

#include <stddef.h>
#include <stdint.h>

/* About 0.29 mm on the retina per degree of eye rotation (standard schematic eye). */
#define EYE_UM_PER_DEG 290
/* The large saccade of "eye moved": 1000 um in 30 ms tops at about 52 um/ms. */
#define EYE_JUMP_NS 30000000LL
/* Command limits: faster drift or a longer jump vector is rejected. */
#define EYE_DRIFT_MAX_UM_S 100000.0
#define EYE_JUMP_MAX_UM 10000

/* The shake. Tremor: a sine on each axis, phases from the seed. */
#define EYE_TREMOR_HZ 80.0
#define EYE_TREMOR_UM 1.0
/* The wandering drift: this speed, a new direction every 100-300 ms. */
#define EYE_WANDER_UM_S 300.0
#define EYE_TURN_MIN_NS 100000000LL
#define EYE_TURN_MAX_NS 300000000LL
/* Microsaccades: one starts 150-350 ms after the one before (about 4 a second). */
#define EYE_MICRO_GAP_MIN_NS 150000000LL
#define EYE_MICRO_GAP_MAX_NS 350000000LL
#define EYE_MICRO_MIN_UM 50.0
#define EYE_MICRO_MAX_UM 250.0
#define EYE_MICRO_MIN_NS 15000000LL
#define EYE_MICRO_MAX_NS 30000000LL
/*
 * The shake is laid out this far after "eye shake"; later the eye keeps
 * the last drift direction with tremor and no more microsaccades. A
 * procedure ends within 20 s.
 */
#define EYE_SHAKE_SPAN_NS 30000000000LL
#define EYE_TURNS_MAX ((int)(EYE_SHAKE_SPAN_NS / EYE_TURN_MIN_NS) + 1)
#define EYE_MICROS_MAX ((int)(EYE_SHAKE_SPAN_NS / EYE_MICRO_GAP_MIN_NS) + 1)

/*
 * A blink. A spontaneous blink lasts about 320 ms from the lid going down
 * to it being up again (Nakamura et al. 2008, 1 kHz camera) or about
 * 200 ms (Schuhmann et al. 2024); the blink laid out from the shake seed
 * ("eye shake <seed> blink") takes a length between the two, and starts
 * 300-1000 ms after the shake. "eye blink <ms>" starts one at once.
 */
#define EYE_BLINK_MIN_NS 200000000LL
#define EYE_BLINK_MAX_NS 320000000LL
#define EYE_BLINK_AT_MIN_NS 300000000LL
#define EYE_BLINK_AT_MAX_NS 1000000000LL
/* "eye blink <ms>" takes 1..this many ms. */
#define EYE_BLINK_CMD_MAX_MS 2000

/* A piece of the wandering drift from t_ns (after "eye shake") on. */
struct eye_turn {
    int64_t t_ns;
    /* Where the wander was when the piece began, and its velocity. */
    double x_um;
    double y_um;
    double vx_um_s;
    double vy_um_s;
};

/* A microsaccade: start (after "eye shake"), duration, vector. */
struct eye_micro {
    int64_t t_ns;
    int64_t dur_ns;
    double dx_um;
    double dy_um;
};

struct eye_model {
    /* 1 once "laser start" set the origin. */
    int started;
    int64_t start_ns;
    double drift_um_s;
    double angle_deg;
    /* The vector the next "eye moved" will move by. */
    int32_t next_dx_um;
    int32_t next_dy_um;
    /* The jump that began; jump_start_ns is -1 before one. */
    int32_t jump_dx_um;
    int32_t jump_dy_um;
    int64_t jump_start_ns;
    /*
     * The shake: on from shake_start_ns; shake_end_ns is -1 while it
     * runs, else the time "eye shake off" froze it.
     */
    int shake;
    uint32_t seed;
    int64_t shake_start_ns;
    int64_t shake_end_ns;
    double phase_x;
    double phase_y;
    int turns;
    struct eye_turn turn[EYE_TURNS_MAX];
    int micros;
    struct eye_micro micro[EYE_MICROS_MAX];
    /* The blink: the eye is not visible from blink_start_ns for blink_ns; -1 before one. */
    int64_t blink_start_ns;
    int64_t blink_ns;
};

/* No drift, no jump, no shake, not started. */
void eye_model_init(struct eye_model *m);

/*
 * "laser start" at now_ns: the origin of the offsets. The drift and the
 * next jump vector are kept; a jump or a shake of an earlier procedure
 * is dropped.
 */
void eye_model_start(struct eye_model *m, int64_t now_ns);

/* 0 when set; -1 for a negative, too fast or not finite speed or a not finite angle. */
int eye_model_set_drift(struct eye_model *m, double um_per_s, double angle_deg);

/* 0 when set; -1 when a component is beyond EYE_JUMP_MAX_UM. */
int eye_model_set_jump(struct eye_model *m, int32_t dx_um, int32_t dy_um);

/*
 * "eye moved" at now_ns: the jump vector set by eye_model_set_jump begins
 * (none when it is 0,0). The vector is used up. 1 when a jump began.
 */
int eye_model_eye_moved(struct eye_model *m, int64_t now_ns);

/*
 * "eye shake <seed>" at now_ns: the shake starts from where the eye is,
 * laid out from seed. -1 before "laser start" or while a shake runs.
 */
int eye_model_shake(struct eye_model *m, uint32_t seed, int64_t now_ns);

/*
 * "eye shake <seed> blink" at now_ns: the shake of eye_model_shake and
 * one blink laid out from the same seed (after the shake's own numbers,
 * so the shake is the same as without the blink): it starts
 * EYE_BLINK_AT_MIN_NS..EYE_BLINK_AT_MAX_NS after now_ns and lasts
 * EYE_BLINK_MIN_NS..EYE_BLINK_MAX_NS. -1 as eye_model_shake.
 */
int eye_model_shake_blink(struct eye_model *m, uint32_t seed, int64_t now_ns);

/*
 * "eye blink <ms>" at now_ns: a blink of ms milliseconds starts now.
 * -1 before "laser start", for ms outside 1..EYE_BLINK_CMD_MAX_MS, or
 * while a blink is on (one that is over is replaced).
 */
int eye_model_blink(struct eye_model *m, int64_t now_ns, int64_t ms);

/* 1 when the tracker can see the eye at t_ns: no blink is on then. */
int eye_model_visible(const struct eye_model *m, int64_t t_ns);

/*
 * The blink for a check outside the source: "source: eye model blink
 * start_ns S blink_ns D", ending in a newline. -1 without a blink or
 * when it does not fit.
 */
int eye_model_blink_line(const struct eye_model *m, char *buf, size_t cap);

/* "eye shake off" at now_ns: the shake part stays where it is. -1 without a running shake. */
int eye_model_shake_off(struct eye_model *m, int64_t now_ns);

/* The offset at t_ns; 0,0 before "laser start" or before its time. */
void eye_model_at(const struct eye_model *m, int64_t t_ns, double *x_um,
                  double *y_um);

/* The speed at t_ns in um/s, exact from the same formulas. */
double eye_model_speed(const struct eye_model *m, int64_t t_ns);

/*
 * The shake for a check outside the source, the events up to until_ns:
 * a head line "source: eye model shake seed S start_ns T end_ns E
 * tremor_hz 80 tremor_um 1 phase_x PX phase_y PY wander_um_s 300
 * turns N micros M", then one "source: eye shake turn K T X Y VX VY" per
 * piece and one "source: eye shake micro K T DUR DX DY" per
 * microsaccade (times after start_ns, um, um/s), each ending in a
 * newline. Calls out once per line; 0, or -1 without a shake.
 */
int eye_model_shake_lines(const struct eye_model *m, int64_t until_ns,
                          void (*out)(const char *line, void *arg), void *arg);

#endif
