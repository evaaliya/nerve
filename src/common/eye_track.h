#ifndef EYE_TRACK_H
#define EYE_TRACK_H

/*
 * Where the eye will be, from the two newest positions the URGENT
 * signals carried. The speed is the change between them over the change
 * of their issue times; the eye is predicted to go on at that speed.
 * No QNX headers and no clock: the caller passes the time.
 */

#include <stdint.h>

struct eye_track {
    /* Samples held, 0..2; index 0 is the newest by issue time. */
    int n;
    int64_t issued_ns[2];
    int32_t x_um[2];
    int32_t y_um[2];
};

void eye_track_init(struct eye_track *tr);

/*
 * A position from an URGENT issued at issued_ns. 1 when it was taken;
 * 0 when it is not newer than the newest sample (two source threads may
 * race, so an older one can arrive later). When the newest sample held
 * was issued more than the URGENT deadline before this one (a silence),
 * it is dropped: the speed is 0 until the next fresh sample.
 */
int eye_track_add(struct eye_track *tr, int32_t x_um, int32_t y_um,
                  int64_t issued_ns);

/* Speed in um/s; 0,0 with fewer than two samples. */
void eye_track_velocity(const struct eye_track *tr, double *vx, double *vy);

/* The length of that speed, um/s. */
double eye_track_speed(const struct eye_track *tr);

/*
 * The eye at t_ns: the newest position plus the speed times the time
 * since its issue. 0,0 with no sample.
 */
void eye_track_predict(const struct eye_track *tr, int64_t t_ns, double *x_um,
                       double *y_um);

#endif
