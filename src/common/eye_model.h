#ifndef EYE_MODEL_H
#define EYE_MODEL_H

/*
 * The simulated eye in source: where the retina is, in um on the retina
 * (x right, y up), as an offset from where it was at "laser start".
 * A slow drift at a constant speed and direction runs from "laser
 * start"; "eye moved" may begin one jump, spread evenly over
 * EYE_JUMP_NS, and the drift goes on during and after it.
 * No QNX headers and no clock: the caller passes the time.
 */

#include <stdint.h>

/* About 0.29 mm on the retina per degree of eye rotation (standard schematic eye). */
#define EYE_UM_PER_DEG 290
/* A jump takes as long as the window between "eye moved" and "eye steady". */
#define EYE_JUMP_NS 300000000LL
/* Command limits: faster drift or a longer jump vector is rejected. */
#define EYE_DRIFT_MAX_UM_S 100000.0
#define EYE_JUMP_MAX_UM 10000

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
};

/* No drift, no jump, not started. */
void eye_model_init(struct eye_model *m);

/*
 * "laser start" at now_ns: the origin of the offsets. The drift and the
 * next jump vector are kept; a jump of an earlier procedure is dropped.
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

/* The offset at t_ns; 0,0 before "laser start" or before its time. */
void eye_model_at(const struct eye_model *m, int64_t t_ns, double *x_um,
                  double *y_um);

/* The speed at t_ns in um/s: the drift, plus the jump inside its window. */
double eye_model_speed(const struct eye_model *m, int64_t t_ns);

#endif
