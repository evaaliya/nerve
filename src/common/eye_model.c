#include "eye_model.h"

#include <math.h>
#include <string.h>

#define PI 3.14159265358979323846

void eye_model_init(struct eye_model *m)
{
    if (m == NULL) {
        return;
    }
    memset(m, 0, sizeof *m);
    m->jump_start_ns = -1;
}

void eye_model_start(struct eye_model *m, int64_t now_ns)
{
    if (m == NULL) {
        return;
    }
    m->started = 1;
    m->start_ns = now_ns;
    m->jump_dx_um = 0;
    m->jump_dy_um = 0;
    m->jump_start_ns = -1;
}

int eye_model_set_drift(struct eye_model *m, double um_per_s, double angle_deg)
{
    if (m == NULL || !isfinite(um_per_s) || !isfinite(angle_deg) ||
        um_per_s < 0.0 || um_per_s > EYE_DRIFT_MAX_UM_S) {
        return -1;
    }
    m->drift_um_s = um_per_s;
    m->angle_deg = angle_deg;
    return 0;
}

int eye_model_set_jump(struct eye_model *m, int32_t dx_um, int32_t dy_um)
{
    if (m == NULL || dx_um > EYE_JUMP_MAX_UM || dx_um < -EYE_JUMP_MAX_UM ||
        dy_um > EYE_JUMP_MAX_UM || dy_um < -EYE_JUMP_MAX_UM) {
        return -1;
    }
    m->next_dx_um = dx_um;
    m->next_dy_um = dy_um;
    return 0;
}

int eye_model_eye_moved(struct eye_model *m, int64_t now_ns)
{
    if (m == NULL || (m->next_dx_um == 0 && m->next_dy_um == 0)) {
        return 0;
    }
    m->jump_dx_um = m->next_dx_um;
    m->jump_dy_um = m->next_dy_um;
    m->jump_start_ns = now_ns;
    m->next_dx_um = 0;
    m->next_dy_um = 0;
    return 1;
}

/* How much of the jump is done at t_ns, 0..1. */
static double jump_done(const struct eye_model *m, int64_t t_ns)
{
    if (m->jump_start_ns < 0 || t_ns <= m->jump_start_ns) {
        return 0.0;
    }
    if (t_ns >= m->jump_start_ns + EYE_JUMP_NS) {
        return 1.0;
    }
    return (double)(t_ns - m->jump_start_ns) / (double)EYE_JUMP_NS;
}

void eye_model_at(const struct eye_model *m, int64_t t_ns, double *x_um,
                  double *y_um)
{
    double x = 0.0;
    double y = 0.0;

    if (m != NULL && m->started && t_ns > m->start_ns) {
        double s = (double)(t_ns - m->start_ns) / 1e9;
        double a = m->angle_deg * PI / 180.0;
        double f = jump_done(m, t_ns);

        x = m->drift_um_s * s * cos(a) + f * m->jump_dx_um;
        y = m->drift_um_s * s * sin(a) + f * m->jump_dy_um;
    }
    if (x_um != NULL) {
        *x_um = x;
    }
    if (y_um != NULL) {
        *y_um = y;
    }
}

double eye_model_speed(const struct eye_model *m, int64_t t_ns)
{
    double a;
    double vx;
    double vy;

    if (m == NULL || !m->started || t_ns < m->start_ns) {
        return 0.0;
    }
    a = m->angle_deg * PI / 180.0;
    vx = m->drift_um_s * cos(a);
    vy = m->drift_um_s * sin(a);
    if (m->jump_start_ns >= 0 && t_ns >= m->jump_start_ns &&
        t_ns < m->jump_start_ns + EYE_JUMP_NS) {
        vx += m->jump_dx_um / ((double)EYE_JUMP_NS / 1e9);
        vy += m->jump_dy_um / ((double)EYE_JUMP_NS / 1e9);
    }
    return sqrt(vx * vx + vy * vy);
}
