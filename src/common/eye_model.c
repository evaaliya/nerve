#include "eye_model.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#define PI 3.14159265358979323846

void eye_model_init(struct eye_model *m)
{
    if (m == NULL) {
        return;
    }
    memset(m, 0, sizeof *m);
    m->jump_start_ns = -1;
    m->shake_end_ns = -1;
    m->blink_start_ns = -1;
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
    m->shake = 0;
    m->shake_end_ns = -1;
    m->turns = 0;
    m->micros = 0;
    m->blink_start_ns = -1;
    m->blink_ns = 0;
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

/* splitmix64: the same numbers for the same seed on every machine. */
static uint64_t next_u64(uint64_t *state)
{
    uint64_t z = (*state += 0x9E3779B97F4A7C15ULL);

    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

/* Uniform in [0, 1). */
static double next_unit(uint64_t *state)
{
    return (double)(next_u64(state) >> 11) * (1.0 / 9007199254740992.0);
}

static int64_t next_ns(uint64_t *state, int64_t lo, int64_t hi)
{
    return lo + (int64_t)(next_unit(state) * (double)(hi - lo));
}

/* Lays out the shake from seed; the state is left after the shake's numbers. */
static int shake_layout(struct eye_model *m, uint32_t seed, int64_t now_ns,
                        uint64_t *state_out);

int eye_model_shake(struct eye_model *m, uint32_t seed, int64_t now_ns)
{
    uint64_t state;

    return shake_layout(m, seed, now_ns, &state);
}

int eye_model_shake_blink(struct eye_model *m, uint32_t seed, int64_t now_ns)
{
    uint64_t state;

    if (shake_layout(m, seed, now_ns, &state) != 0) {
        return -1;
    }
    m->blink_start_ns = now_ns + next_ns(&state, EYE_BLINK_AT_MIN_NS, EYE_BLINK_AT_MAX_NS);
    m->blink_ns = next_ns(&state, EYE_BLINK_MIN_NS, EYE_BLINK_MAX_NS);
    return 0;
}

int eye_model_blink(struct eye_model *m, int64_t now_ns, int64_t ms)
{
    if (m == NULL || !m->started || now_ns < m->start_ns || ms < 1 ||
        ms > EYE_BLINK_CMD_MAX_MS || !eye_model_visible(m, now_ns)) {
        return -1;
    }
    m->blink_start_ns = now_ns;
    m->blink_ns = ms * 1000000LL;
    return 0;
}

int eye_model_visible(const struct eye_model *m, int64_t t_ns)
{
    if (m == NULL || m->blink_start_ns < 0) {
        return 1;
    }
    return t_ns < m->blink_start_ns || t_ns >= m->blink_start_ns + m->blink_ns;
}

int eye_model_blink_line(const struct eye_model *m, char *buf, size_t cap)
{
    int w;

    if (m == NULL || buf == NULL || cap == 0 || m->blink_start_ns < 0) {
        return -1;
    }
    w = snprintf(buf, cap, "source: eye model blink start_ns %lld blink_ns %lld\n",
                 (long long)m->blink_start_ns, (long long)m->blink_ns);
    if (w < 0 || (size_t)w >= cap) {
        return -1;
    }
    return w;
}

static int shake_layout(struct eye_model *m, uint32_t seed, int64_t now_ns,
                        uint64_t *state_out)
{
    uint64_t state = seed;
    int64_t t = 0;
    double x = 0.0;
    double y = 0.0;
    int k = 0;

    if (m == NULL || !m->started || now_ns < m->start_ns ||
        (m->shake && m->shake_end_ns < 0)) {
        return -1;
    }
    m->shake = 1;
    m->seed = seed;
    m->shake_start_ns = now_ns;
    m->shake_end_ns = -1;
    m->phase_x = 2.0 * PI * next_unit(&state);
    m->phase_y = 2.0 * PI * next_unit(&state);
    while (k < EYE_TURNS_MAX) {
        double a = 2.0 * PI * next_unit(&state);
        int64_t dt;

        m->turn[k].t_ns = t;
        m->turn[k].x_um = x;
        m->turn[k].y_um = y;
        m->turn[k].vx_um_s = EYE_WANDER_UM_S * cos(a);
        m->turn[k].vy_um_s = EYE_WANDER_UM_S * sin(a);
        dt = next_ns(&state, EYE_TURN_MIN_NS, EYE_TURN_MAX_NS);
        x += m->turn[k].vx_um_s * (double)dt / 1e9;
        y += m->turn[k].vy_um_s * (double)dt / 1e9;
        k++;
        t += dt;
        if (t >= EYE_SHAKE_SPAN_NS) {
            break;
        }
    }
    m->turns = k;
    t = 0;
    k = 0;
    while (k < EYE_MICROS_MAX) {
        double len;
        double a;

        t += next_ns(&state, EYE_MICRO_GAP_MIN_NS, EYE_MICRO_GAP_MAX_NS);
        if (t >= EYE_SHAKE_SPAN_NS) {
            break;
        }
        len = EYE_MICRO_MIN_UM + next_unit(&state) * (EYE_MICRO_MAX_UM - EYE_MICRO_MIN_UM);
        a = 2.0 * PI * next_unit(&state);
        m->micro[k].t_ns = t;
        m->micro[k].dur_ns = next_ns(&state, EYE_MICRO_MIN_NS, EYE_MICRO_MAX_NS);
        m->micro[k].dx_um = len * cos(a);
        m->micro[k].dy_um = len * sin(a);
        k++;
    }
    m->micros = k;
    *state_out = state;
    return 0;
}

int eye_model_shake_off(struct eye_model *m, int64_t now_ns)
{
    if (m == NULL || !m->shake || m->shake_end_ns >= 0) {
        return -1;
    }
    m->shake_end_ns = now_ns < m->shake_start_ns ? m->shake_start_ns : now_ns;
    return 0;
}

/* Done part 0..1 of a smooth saccade s ns into its dur_ns, and its rate per second. */
static double saccade_done(int64_t s, int64_t dur, double *rate)
{
    double d = (double)dur;

    if (rate != NULL) {
        *rate = 0.0;
    }
    if (s <= 0) {
        return 0.0;
    }
    if (s >= dur) {
        return 1.0;
    }
    if (rate != NULL) {
        *rate = PI / (2.0 * d / 1e9) * sin(PI * (double)s / d);
    }
    return (1.0 - cos(PI * (double)s / d)) / 2.0;
}

/* The piece of the wander at tau ns after the shake began. */
static int turn_at(const struct eye_model *m, int64_t tau)
{
    int lo = 0;
    int hi = m->turns - 1;

    while (lo < hi) {
        int mid = (lo + hi + 1) / 2;

        if (m->turn[mid].t_ns <= tau) {
            lo = mid;
        } else {
            hi = mid - 1;
        }
    }
    return lo;
}

/* The shake part at t_ns; its velocity when moving. */
static void shake_at(const struct eye_model *m, int64_t t_ns, double *x,
                     double *y, double *vx, double *vy)
{
    int64_t tau;
    double s;
    double w = 2.0 * PI * EYE_TREMOR_HZ;
    int moving;
    int k;

    *x = *y = *vx = *vy = 0.0;
    if (!m->shake || t_ns <= m->shake_start_ns || m->turns == 0) {
        return;
    }
    moving = m->shake_end_ns < 0 || t_ns < m->shake_end_ns;
    if (!moving) {
        t_ns = m->shake_end_ns;
    }
    tau = t_ns - m->shake_start_ns;
    s = (double)tau / 1e9;
    /* The tremor starts at 0, so the eye does not step when the shake begins. */
    *x = EYE_TREMOR_UM * (sin(w * s + m->phase_x) - sin(m->phase_x));
    *y = EYE_TREMOR_UM * (sin(w * s + m->phase_y) - sin(m->phase_y));
    if (moving) {
        *vx = EYE_TREMOR_UM * w * cos(w * s + m->phase_x);
        *vy = EYE_TREMOR_UM * w * cos(w * s + m->phase_y);
    }
    k = turn_at(m, tau);
    *x += m->turn[k].x_um + m->turn[k].vx_um_s * (double)(tau - m->turn[k].t_ns) / 1e9;
    *y += m->turn[k].y_um + m->turn[k].vy_um_s * (double)(tau - m->turn[k].t_ns) / 1e9;
    if (moving) {
        *vx += m->turn[k].vx_um_s;
        *vy += m->turn[k].vy_um_s;
    }
    for (k = 0; k < m->micros && m->micro[k].t_ns < tau; k++) {
        double rate;
        double f = saccade_done(tau - m->micro[k].t_ns, m->micro[k].dur_ns, &rate);

        *x += f * m->micro[k].dx_um;
        *y += f * m->micro[k].dy_um;
        if (moving) {
            *vx += rate * m->micro[k].dx_um;
            *vy += rate * m->micro[k].dy_um;
        }
    }
}

static void model_at(const struct eye_model *m, int64_t t_ns, double *x,
                     double *y, double *vx, double *vy)
{
    double a;
    double f;
    double rate;
    double sx;
    double sy;
    double svx;
    double svy;

    *x = *y = *vx = *vy = 0.0;
    if (m == NULL || !m->started || t_ns <= m->start_ns) {
        return;
    }
    a = m->angle_deg * PI / 180.0;
    *x = m->drift_um_s * (double)(t_ns - m->start_ns) / 1e9 * cos(a);
    *y = m->drift_um_s * (double)(t_ns - m->start_ns) / 1e9 * sin(a);
    *vx = m->drift_um_s * cos(a);
    *vy = m->drift_um_s * sin(a);
    if (m->jump_start_ns >= 0) {
        f = saccade_done(t_ns - m->jump_start_ns, EYE_JUMP_NS, &rate);
        *x += f * m->jump_dx_um;
        *y += f * m->jump_dy_um;
        *vx += rate * m->jump_dx_um;
        *vy += rate * m->jump_dy_um;
    }
    shake_at(m, t_ns, &sx, &sy, &svx, &svy);
    *x += sx;
    *y += sy;
    *vx += svx;
    *vy += svy;
}

void eye_model_at(const struct eye_model *m, int64_t t_ns, double *x_um,
                  double *y_um)
{
    double x;
    double y;
    double vx;
    double vy;

    model_at(m, t_ns, &x, &y, &vx, &vy);
    if (x_um != NULL) {
        *x_um = x;
    }
    if (y_um != NULL) {
        *y_um = y;
    }
}

double eye_model_speed(const struct eye_model *m, int64_t t_ns)
{
    double x;
    double y;
    double vx;
    double vy;

    model_at(m, t_ns, &x, &y, &vx, &vy);
    return sqrt(vx * vx + vy * vy);
}

int eye_model_shake_lines(const struct eye_model *m, int64_t until_ns,
                          void (*out)(const char *line, void *arg), void *arg)
{
    char line[256];
    int64_t tau;
    int turns;
    int micros;
    int k;

    if (m == NULL || out == NULL || !m->shake) {
        return -1;
    }
    tau = until_ns - m->shake_start_ns;
    if (m->shake_end_ns >= 0 && m->shake_end_ns < until_ns) {
        tau = m->shake_end_ns - m->shake_start_ns;
    }
    for (turns = 0; turns < m->turns && m->turn[turns].t_ns <= tau; turns++) {
    }
    if (turns == 0 && m->turns > 0) {
        turns = 1;
    }
    for (micros = 0; micros < m->micros && m->micro[micros].t_ns <= tau; micros++) {
    }
    snprintf(line, sizeof line,
             "source: eye model shake seed %lu start_ns %lld end_ns %lld "
             "tremor_hz %.0f tremor_um %.3f phase_x %.9f phase_y %.9f "
             "wander_um_s %.0f turns %d micros %d\n",
             (unsigned long)m->seed, (long long)m->shake_start_ns,
             (long long)m->shake_end_ns, EYE_TREMOR_HZ, EYE_TREMOR_UM,
             m->phase_x, m->phase_y, EYE_WANDER_UM_S, turns, micros);
    out(line, arg);
    for (k = 0; k < turns; k++) {
        snprintf(line, sizeof line,
                 "source: eye shake turn %d %lld %.6f %.6f %.6f %.6f\n", k + 1,
                 (long long)m->turn[k].t_ns, m->turn[k].x_um, m->turn[k].y_um,
                 m->turn[k].vx_um_s, m->turn[k].vy_um_s);
        out(line, arg);
    }
    for (k = 0; k < micros; k++) {
        snprintf(line, sizeof line,
                 "source: eye shake micro %d %lld %lld %.6f %.6f\n", k + 1,
                 (long long)m->micro[k].t_ns, (long long)m->micro[k].dur_ns,
                 m->micro[k].dx_um, m->micro[k].dy_um);
        out(line, arg);
    }
    return 0;
}
