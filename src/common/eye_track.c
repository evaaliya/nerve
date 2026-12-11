#include "eye_track.h"
#include "signal_msg.h"

#include <math.h>
#include <string.h>

void eye_track_init(struct eye_track *tr)
{
    if (tr != NULL) {
        memset(tr, 0, sizeof *tr);
    }
}

int eye_track_add(struct eye_track *tr, int32_t x_um, int32_t y_um,
                  int64_t issued_ns)
{
    if (tr == NULL || (tr->n > 0 && issued_ns <= tr->issued_ns[0]) ||
        (tr->blind && issued_ns <= tr->hidden_ns)) {
        return 0;
    }
    tr->hidden = 0;
    /* A sample past the URGENT deadline takes no part in the speed. */
    if (tr->n > 0 && issued_ns - tr->issued_ns[0] > SIGNAL_DEADLINE_URGENT_NS) {
        tr->n = 0;
    }
    tr->issued_ns[1] = tr->issued_ns[0];
    tr->x_um[1] = tr->x_um[0];
    tr->y_um[1] = tr->y_um[0];
    tr->issued_ns[0] = issued_ns;
    tr->x_um[0] = x_um;
    tr->y_um[0] = y_um;
    if (tr->n < 2) {
        tr->n++;
    }
    if (tr->n >= 2) {
        tr->blind = 0;
    }
    return 1;
}

int eye_track_hide(struct eye_track *tr, int64_t issued_ns)
{
    if (tr == NULL || (tr->n > 0 && issued_ns <= tr->issued_ns[0]) ||
        (tr->blind && issued_ns <= tr->hidden_ns)) {
        return 0;
    }
    tr->n = 0;
    tr->hidden = 1;
    tr->blind = 1;
    tr->hidden_ns = issued_ns;
    return 1;
}

int eye_track_blind(const struct eye_track *tr)
{
    return tr != NULL && (tr->hidden || tr->blind);
}

void eye_track_velocity(const struct eye_track *tr, double *vx, double *vy)
{
    double x = 0.0;
    double y = 0.0;

    if (tr != NULL && tr->n >= 2 && tr->issued_ns[0] > tr->issued_ns[1]) {
        double dt = (double)(tr->issued_ns[0] - tr->issued_ns[1]) / 1e9;

        x = (double)(tr->x_um[0] - tr->x_um[1]) / dt;
        y = (double)(tr->y_um[0] - tr->y_um[1]) / dt;
    }
    if (vx != NULL) {
        *vx = x;
    }
    if (vy != NULL) {
        *vy = y;
    }
}

double eye_track_speed(const struct eye_track *tr)
{
    double vx;
    double vy;

    eye_track_velocity(tr, &vx, &vy);
    return sqrt(vx * vx + vy * vy);
}

void eye_track_predict(const struct eye_track *tr, int64_t t_ns, double *x_um,
                       double *y_um)
{
    double x = 0.0;
    double y = 0.0;

    if (tr != NULL && tr->n > 0) {
        double vx;
        double vy;
        double s = (double)(t_ns - tr->issued_ns[0]) / 1e9;

        eye_track_velocity(tr, &vx, &vy);
        x = tr->x_um[0] + vx * s;
        y = tr->y_um[0] + vy * s;
    }
    if (x_um != NULL) {
        *x_um = x;
    }
    if (y_um != NULL) {
        *y_um = y;
    }
}
