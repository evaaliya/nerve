#include "eye_model.h"
#include "eye_track.h"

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

#define MS 1000000LL
#define T0 (10000 * MS)

static void test_model_drift(void)
{
    struct eye_model m;
    double x;
    double y;

    eye_model_init(&m);
    eye_model_at(&m, T0 + 500 * MS, &x, &y);
    expect_near("model: not started, x 0", x, 0.0, 1e-9);
    expect_near("model: not started, y 0", y, 0.0, 1e-9);
    expect_int("model: drift 300 um/s at 30 degrees", eye_model_set_drift(&m, 300.0, 30.0), 0);
    eye_model_start(&m, T0);
    eye_model_at(&m, T0, &x, &y);
    expect_near("model: at laser start, x 0", x, 0.0, 1e-9);
    expect_near("model: at laser start, y 0", y, 0.0, 1e-9);
    eye_model_at(&m, T0 - 5 * MS, &x, &y);
    expect_near("model: before laser start, x 0", x, 0.0, 1e-9);
    eye_model_at(&m, T0 + 2000 * MS, &x, &y);
    expect_near("model: 2 s of drift, x 600 cos 30", x, 600.0 * cos(3.14159265358979323846 / 6.0), 1e-6);
    expect_near("model: 2 s of drift, y 600 sin 30", y, 600.0 * sin(3.14159265358979323846 / 6.0), 1e-6);
    expect_near("model: drift speed", eye_model_speed(&m, T0 + 100 * MS), 300.0, 1e-9);
    expect_int("model: negative drift rejected", eye_model_set_drift(&m, -1.0, 0.0), -1);
    expect_int("model: drift over the limit rejected",
               eye_model_set_drift(&m, EYE_DRIFT_MAX_UM_S + 1.0, 0.0), -1);
    expect_int("model: NaN angle rejected", eye_model_set_drift(&m, 1.0, NAN), -1);
    expect_near("model: a rejected drift keeps the old one", m.drift_um_s, 300.0, 1e-9);
}

static void test_model_jump(void)
{
    struct eye_model m;
    int64_t tj = T0 + 400 * MS;
    double x;
    double y;

    eye_model_init(&m);
    (void)eye_model_set_drift(&m, 300.0, 0.0);
    eye_model_start(&m, T0);
    expect_int("jump: eye moved with no vector begins nothing",
               eye_model_eye_moved(&m, tj), 0);
    expect_int("jump: no jump yet", m.jump_start_ns, -1);
    expect_int("jump: vector over the limit rejected",
               eye_model_set_jump(&m, EYE_JUMP_MAX_UM + 1, 0), -1);
    expect_int("jump: vector 0 1000", eye_model_set_jump(&m, 0, 1000), 0);
    expect_int("jump: eye moved begins it", eye_model_eye_moved(&m, tj), 1);
    eye_model_at(&m, tj, &x, &y);
    expect_near("jump: at its start, x is the drift", x, 120.0, 1e-6);
    expect_near("jump: at its start, y 0", y, 0.0, 1e-6);
    eye_model_at(&m, tj + 15 * MS, &x, &y);
    expect_near("jump: middle, x the drift goes on", x, 124.5, 1e-6);
    expect_near("jump: middle, y half the jump", y, 500.0, 1e-6);
    eye_model_at(&m, tj + EYE_JUMP_NS, &x, &y);
    expect_near("jump: at its end, y the whole jump", y, 1000.0, 1e-6);
    eye_model_at(&m, tj + 1000 * MS, &x, &y);
    expect_near("jump: after it, y stays", y, 1000.0, 1e-6);
    expect_near("jump: after it, x drifts on", x, 420.0, 1e-6);
    /* The top speed is pi L / (2 D): 1000 um in 30 ms, about 52360 um/s. */
    expect_near("jump: speed at its middle",
                eye_model_speed(&m, tj + 15 * MS),
                sqrt(300.0 * 300.0 + pow(3.14159265358979323846 * 1000.0 / 0.06, 2.0)), 1e-6);
    expect_near("jump: speed after it is the drift",
                eye_model_speed(&m, tj + EYE_JUMP_NS), 300.0, 1e-9);
    expect_int("jump: a second eye moved begins nothing, the vector is used",
               eye_model_eye_moved(&m, tj + 600 * MS), 0);
    eye_model_start(&m, T0 + 5000 * MS);
    expect_int("jump: a new laser start drops the old jump", m.jump_start_ns, -1);
}

static void test_track(void)
{
    struct eye_track tr;
    double vx;
    double vy;
    double x;
    double y;

    eye_track_init(&tr);
    eye_track_predict(&tr, T0, &x, &y);
    expect_near("track: no sample predicts 0", x + y, 0.0, 1e-9);
    expect_int("track: first sample taken", eye_track_add(&tr, 100, -50, T0), 1);
    eye_track_velocity(&tr, &vx, &vy);
    expect_near("track: one sample, speed 0", fabs(vx) + fabs(vy), 0.0, 1e-9);
    eye_track_predict(&tr, T0 + 30 * MS, &x, &y);
    expect_near("track: one sample predicts that sample, x", x, 100.0, 1e-9);
    expect_near("track: one sample predicts that sample, y", y, -50.0, 1e-9);
    expect_int("track: second sample taken", eye_track_add(&tr, 106, -42, T0 + 20 * MS), 1);
    eye_track_velocity(&tr, &vx, &vy);
    expect_near("track: two samples, vx 300 um/s", vx, 300.0, 1e-6);
    expect_near("track: two samples, vy 400 um/s", vy, 400.0, 1e-6);
    expect_near("track: speed 500 um/s", eye_track_speed(&tr), 500.0, 1e-6);
    eye_track_predict(&tr, T0 + 50 * MS, &x, &y);
    expect_near("track: 30 ms ahead, x", x, 115.0, 1e-6);
    expect_near("track: 30 ms ahead, y", y, -30.0, 1e-6);
    expect_int("track: a sample older than the newest is ignored",
               eye_track_add(&tr, 9999, 9999, T0 + 10 * MS), 0);
    expect_int("track: a sample as old as the newest is ignored",
               eye_track_add(&tr, 9999, 9999, T0 + 20 * MS), 0);
    expect_near("track: the speed stays", eye_track_speed(&tr), 500.0, 1e-6);
    expect_int("track: a third sample taken", eye_track_add(&tr, 106, -42, T0 + 40 * MS), 1);
    expect_near("track: the oldest falls out, speed 0", eye_track_speed(&tr), 0.0, 1e-9);
    expect_int("track: two samples held", tr.n, 2);
}

/*
 * A silence, then a saccade: the last sample before a relay died is 2 s
 * old when the first new one comes, 1000 um away. The old one is past the
 * URGENT deadline, so it takes no part in the speed; the speed is 0 until
 * the second fresh sample.
 */
static void test_track_stale(void)
{
    struct eye_track tr;
    double x;
    double y;

    eye_track_init(&tr);
    (void)eye_track_add(&tr, 0, 0, T0);
    (void)eye_track_add(&tr, 1, 0, T0 + 2 * MS);
    expect_int("stale: new sample after 2 s taken",
               eye_track_add(&tr, 1001, 0, T0 + 2 * MS + 2000 * MS), 1);
    expect_near("stale: the old sample takes no part, speed 0", eye_track_speed(&tr), 0.0, 1e-9);
    expect_int("stale: only the fresh sample held", tr.n, 1);
    eye_track_predict(&tr, T0 + 2012 * MS, &x, &y);
    expect_near("stale: predicts the fresh sample, x", x, 1001.0, 1e-9);
    expect_int("stale: second fresh sample taken",
               eye_track_add(&tr, 1007, 8, T0 + 2022 * MS), 1);
    expect_near("stale: two fresh samples, speed 500 um/s", eye_track_speed(&tr), 500.0, 1e-6);
    /* A gap of exactly the deadline still counts; one ns more does not. */
    eye_track_init(&tr);
    (void)eye_track_add(&tr, 0, 0, T0);
    (void)eye_track_add(&tr, 31, 0, T0 + 31 * MS);
    expect_near("stale: a gap of 31 ms still counts", eye_track_speed(&tr), 1000.0, 1e-6);
    eye_track_init(&tr);
    (void)eye_track_add(&tr, 0, 0, T0);
    (void)eye_track_add(&tr, 31, 0, T0 + 31 * MS + 1);
    expect_near("stale: a gap over 31 ms does not", eye_track_speed(&tr), 0.0, 1e-9);
}

#define PI_D 3.14159265358979323846

/* The shake alone: the same model with the other parts taken out. */
static struct eye_model shaken;
static struct eye_model no_micro;
static struct eye_model tremor_only;

static void shake_setup(uint32_t seed)
{
    int k;

    eye_model_init(&shaken);
    eye_model_start(&shaken, T0);
    (void)eye_model_shake(&shaken, seed, T0 + 100 * MS);
    no_micro = shaken;
    no_micro.micros = 0;
    tremor_only = no_micro;
    for (k = 0; k < tremor_only.turns; k++) {
        tremor_only.turn[k].x_um = 0.0;
        tremor_only.turn[k].y_um = 0.0;
        tremor_only.turn[k].vx_um_s = 0.0;
        tremor_only.turn[k].vy_um_s = 0.0;
    }
}

/* The microsaccade part at t: the shake minus the same shake without them. */
static void micro_part(int64_t t, double *x, double *y)
{
    double ax;
    double ay;
    double bx;
    double by;

    eye_model_at(&shaken, t, &ax, &ay);
    eye_model_at(&no_micro, t, &bx, &by);
    *x = ax - bx;
    *y = ay - by;
}

static void test_micro_profile(void)
{
    const struct eye_micro *mc;
    int64_t t0;
    double bx;
    double by;
    double x;
    double y;
    double len;
    double h = 0.01 * MS;
    double x1;
    double y1;
    double x2;
    double y2;
    double peak;

    shake_setup(12345);
    expect_int("micro: the shake has microsaccades", shaken.micros > 10, 1);
    mc = &shaken.micro[3];
    t0 = shaken.shake_start_ns + mc->t_ns;
    len = hypot(mc->dx_um, mc->dy_um);
    micro_part(t0, &bx, &by);
    micro_part(t0 + mc->dur_ns / 2, &x, &y);
    /* dur_ns / 2 drops half a ns of an odd duration. */
    expect_near("micro: at its middle, half the vector, x", x - bx, mc->dx_um / 2.0, 1e-3);
    expect_near("micro: at its middle, half the vector, y", y - by, mc->dy_um / 2.0, 1e-3);
    micro_part(t0 + mc->dur_ns, &x, &y);
    expect_near("micro: at its end, the whole vector, x", x - bx, mc->dx_um, 1e-6);
    expect_near("micro: at its end, the whole vector, y", y - by, mc->dy_um, 1e-6);
    micro_part(t0 + mc->dur_ns + 50 * MS, &x, &y);
    expect_near("micro: after it, the eye stays moved", hypot(x - bx - mc->dx_um, y - by - mc->dy_um), 0.0, 1e-6);
    /* The step function of speed: the derivative is 0 at both ends. */
    micro_part(t0 + (int64_t)h, &x1, &y1);
    /* Linear would be L h / D, about 0.1 um in 10 us; the smooth start moves under 0.001 um. */
    expect_near("micro: starts from rest (under 0.001 um in its first 10 us)", hypot(x1 - bx, y1 - by), 0.0, 1e-3);
    micro_part(t0 + mc->dur_ns / 2 - (int64_t)h, &x1, &y1);
    micro_part(t0 + mc->dur_ns / 2 + (int64_t)h, &x2, &y2);
    peak = hypot(x2 - x1, y2 - y1) / (2.0 * h / 1e9);
    expect_near("micro: top speed pi L / (2 D) at its middle (um/s)", peak,
                PI_D * len / (2.0 * (double)mc->dur_ns / 1e9), 1.0);
    expect_int("micro: the top speed is 2.6-26 um/ms",
               peak >= 2600.0 && peak <= 26200.0, 1);
}

static void test_tremor(void)
{
    double x;
    double y;
    double lo = 1e9;
    double hi = -1e9;
    double x2;
    double y2;
    int64_t t;
    int64_t base;

    shake_setup(777);
    eye_model_at(&tremor_only, tremor_only.shake_start_ns, &x, &y);
    expect_near("tremor: 0 when the shake starts", hypot(x, y), 0.0, 1e-9);
    base = tremor_only.shake_start_ns + 1000 * MS;
    for (t = base; t < base + 12500000LL; t += 10000) {
        eye_model_at(&tremor_only, t, &x, &y);
        lo = x < lo ? x : lo;
        hi = x > hi ? x : hi;
    }
    expect_near("tremor: 1 um each way, 2 um from low to high on x", hi - lo, 2.0, 1e-3);
    eye_model_at(&tremor_only, base + 3 * MS, &x, &y);
    eye_model_at(&tremor_only, base + 3 * MS + 12500000LL, &x2, &y2);
    expect_near("tremor: 80 Hz, the same place 12.5 ms later", hypot(x2 - x, y2 - y), 0.0, 1e-6);
    expect_near("tremor: top speed 2 pi 80 um/s on one axis or less",
                eye_model_speed(&tremor_only, base + 5 * MS) <= 2.0 * PI_D * 80.0 * sqrt(2.0) + 1e-6, 1.0, 0.0);
}

static void test_seed(void)
{
    static struct eye_model a;
    static struct eye_model b;
    static struct eye_model c;
    int same = 1;
    int k;

    eye_model_init(&a);
    eye_model_start(&a, T0);
    (void)eye_model_shake(&a, 42, T0 + 5 * MS);
    eye_model_init(&b);
    eye_model_start(&b, T0 + 7 * MS);
    (void)eye_model_shake(&b, 42, T0 + 50 * MS);
    eye_model_init(&c);
    eye_model_start(&c, T0);
    (void)eye_model_shake(&c, 43, T0 + 5 * MS);
    same = a.turns == b.turns && a.micros == b.micros &&
           a.phase_x == b.phase_x && a.phase_y == b.phase_y;
    for (k = 0; same && k < a.turns; k++) {
        same = memcmp(&a.turn[k], &b.turn[k], sizeof a.turn[k]) == 0;
    }
    for (k = 0; same && k < a.micros; k++) {
        same = memcmp(&a.micro[k], &b.micro[k], sizeof a.micro[k]) == 0;
    }
    expect_int("seed: the same seed lays out the same shake", same, 1);
    expect_int("seed: another seed lays out another one",
               a.micro[0].t_ns != c.micro[0].t_ns || a.micro[0].dx_um != c.micro[0].dx_um, 1);
    {
        double ax;
        double ay;
        double bx;
        double by;

        eye_model_at(&a, a.shake_start_ns + 1234 * MS, &ax, &ay);
        eye_model_at(&b, b.shake_start_ns + 1234 * MS, &bx, &by);
        expect_near("seed: the same eye at the same time after the shake began",
                    hypot(ax - bx, ay - by), 0.0, 1e-9);
    }
}

static void test_wander(void)
{
    int k;
    int ok_turn = 1;
    int ok_join = 1;
    int ok_micro = 1;
    int64_t last = 0;
    double sx;
    double sy;
    double x;
    double y;

    shake_setup(2026);
    for (k = 0; k < shaken.turns; k++) {
        const struct eye_turn *tn = &shaken.turn[k];

        if (fabs(hypot(tn->vx_um_s, tn->vy_um_s) - 300.0) > 1e-6) {
            ok_turn = 0;
        }
        if (k > 0) {
            int64_t gap = tn->t_ns - shaken.turn[k - 1].t_ns;
            double ex = shaken.turn[k - 1].x_um + shaken.turn[k - 1].vx_um_s * (double)gap / 1e9;
            double ey = shaken.turn[k - 1].y_um + shaken.turn[k - 1].vy_um_s * (double)gap / 1e9;

            if (gap < EYE_TURN_MIN_NS || gap > EYE_TURN_MAX_NS) {
                ok_turn = 0;
            }
            if (hypot(ex - tn->x_um, ey - tn->y_um) > 1e-6) {
                ok_join = 0;
            }
        }
    }
    expect_int("wander: 300 um/s, a new direction every 100-300 ms", ok_turn, 1);
    expect_int("wander: no step where the direction turns", ok_join, 1);
    for (k = 0; k < shaken.micros; k++) {
        const struct eye_micro *mc = &shaken.micro[k];
        double len = hypot(mc->dx_um, mc->dy_um);
        int64_t gap = mc->t_ns - last;

        if (gap < EYE_MICRO_GAP_MIN_NS || gap > EYE_MICRO_GAP_MAX_NS || len < 50.0 ||
            len > 250.0 || mc->dur_ns < EYE_MICRO_MIN_NS || mc->dur_ns > EYE_MICRO_MAX_NS) {
            ok_micro = 0;
        }
        last = mc->t_ns;
    }
    expect_int("wander: microsaccades 150-350 ms apart, 50-250 um, 15-30 ms", ok_micro, 1);
    expect_int("wander: about 4 microsaccades a second over 30 s (86..200)",
               shaken.micros >= 86 && shaken.micros <= 200, 1);
    /* The exact speed against the change of place over 2 us, anywhere. */
    {
        int bad = 0;

        for (k = 1; k < 400; k++) {
            int64_t t = shaken.shake_start_ns + (int64_t)k * 7 * MS + 333;
            double v = eye_model_speed(&shaken, t);

            eye_model_at(&shaken, t - 1000, &sx, &sy);
            eye_model_at(&shaken, t + 1000, &x, &y);
            if (fabs(hypot(x - sx, y - sy) / 2e-6 - v) > 0.5 + v * 1e-4) {
                bad++;
            }
        }
        expect_int("wander: eye_model_speed is the change of eye_model_at", bad, 0);
    }
    expect_int("shake: off freezes it", eye_model_shake_off(&shaken, shaken.shake_start_ns + 500 * MS), 0);
    eye_model_at(&shaken, shaken.shake_start_ns + 500 * MS, &sx, &sy);
    eye_model_at(&shaken, shaken.shake_start_ns + 900 * MS, &x, &y);
    expect_near("shake: after off the eye stays", hypot(x - sx, y - sy), 0.0, 1e-9);
    expect_near("shake: after off the speed is 0", eye_model_speed(&shaken, shaken.shake_start_ns + 900 * MS), 0.0, 1e-9);
    expect_int("shake: a second off is refused", eye_model_shake_off(&shaken, shaken.shake_start_ns + 950 * MS), -1);
    {
        static struct eye_model m;

        eye_model_init(&m);
        expect_int("shake: refused before laser start", eye_model_shake(&m, 1, T0), -1);
        eye_model_start(&m, T0);
        expect_int("shake: taken after laser start", eye_model_shake(&m, 1, T0 + MS), 0);
        expect_int("shake: refused while shaking", eye_model_shake(&m, 2, T0 + 2 * MS), -1);
        eye_model_start(&m, T0 + 5000 * MS);
        expect_int("shake: a new laser start drops it", m.shake, 0);
    }
}

static void line_count(const char *line, void *arg)
{
    int *n = arg;

    (void)line;
    (*n)++;
}

static void test_shake_lines(void)
{
    int n = 0;

    shake_setup(9);
    expect_int("lines: the shake prints", eye_model_shake_lines(&shaken, shaken.shake_start_ns + 2000 * MS, line_count, &n), 0);
    expect_int("lines: head plus the turns and microsaccades up to then", n > 1 + 6 + 5 && n < 1 + 21 + 14, 1);
}

/* A blink: the eye goes on moving, the tracker cannot see it, the track restarts. */
static void test_blink(void)
{
    static struct eye_model a;
    static struct eye_model b;
    struct eye_track tr;
    char line[128];
    double xa;
    double ya;
    double xb;
    double yb;
    int k;
    int same = 1;

    eye_model_init(&a);
    eye_model_init(&b);
    expect_int("blink: none before laser start", eye_model_blink(&a, T0, 250), -1);
    expect_int("blink: visible without a blink", eye_model_visible(&a, T0), 1);
    expect_int("blink: no line without a blink", eye_model_blink_line(&a, line, sizeof line), -1);
    eye_model_start(&a, T0);
    eye_model_start(&b, T0);
    expect_int("blink: shake 7", eye_model_shake(&a, 7, T0), 0);
    expect_int("blink: shake 7 with a blink", eye_model_shake_blink(&b, 7, T0), 0);
    for (k = 0; k <= 3000; k++) {
        eye_model_at(&a, T0 + k * MS, &xa, &ya);
        eye_model_at(&b, T0 + k * MS, &xb, &yb);
        if (xa != xb || ya != yb) {
            same = 0;
        }
    }
    expect_int("blink: the eye moves the same with and without the blink (3 s)", same, 1);
    expect_int("blink: starts 300-1000 ms after the shake",
               b.blink_start_ns >= T0 + 300 * MS && b.blink_start_ns < T0 + 1000 * MS, 1);
    expect_int("blink: lasts 200-320 ms", b.blink_ns >= 200 * MS && b.blink_ns < 320 * MS, 1);
    expect_int("blink: visible just before", eye_model_visible(&b, b.blink_start_ns - 1), 1);
    expect_int("blink: not visible at its start", eye_model_visible(&b, b.blink_start_ns), 0);
    expect_int("blink: not visible at its last ns",
               eye_model_visible(&b, b.blink_start_ns + b.blink_ns - 1), 0);
    expect_int("blink: visible again at its end",
               eye_model_visible(&b, b.blink_start_ns + b.blink_ns), 1);
    eye_model_start(&a, T0);
    expect_int("blink: the same seed lays out the same blink",
               eye_model_shake_blink(&a, 7, T0) == 0 &&
               a.blink_start_ns == b.blink_start_ns && a.blink_ns == b.blink_ns, 1);
    eye_model_start(&a, T0);
    expect_int("blink: another seed, another blink",
               eye_model_shake_blink(&a, 8, T0) == 0 && a.blink_start_ns != b.blink_start_ns, 1);
    snprintf(line, sizeof line, "source: eye model blink start_ns %lld blink_ns %lld\n",
             (long long)b.blink_start_ns, (long long)b.blink_ns);
    {
        char got[128];

        expect_int("blink: model line written", eye_model_blink_line(&b, got, sizeof got) > 0, 1);
        expect_int("blink: model line text", strcmp(got, line), 0);
    }
    eye_model_start(&b, T0 + 5000 * MS);
    expect_int("blink: a new laser start drops the old blink", b.blink_start_ns, -1);
    expect_int("blink: eye blink 250", eye_model_blink(&b, T0 + 5100 * MS, 250), 0);
    expect_int("blink: a second one while it is on is refused",
               eye_model_blink(&b, T0 + 5200 * MS, 100), -1);
    expect_int("blink: 0 ms is refused", eye_model_blink(&b, T0 + 6000 * MS, 0), -1);
    expect_int("blink: over the limit is refused",
               eye_model_blink(&b, T0 + 6000 * MS, EYE_BLINK_CMD_MAX_MS + 1), -1);

    /* The track: a hidden sample empties it; two visible ones make it again. */
    eye_track_init(&tr);
    expect_int("track: blind at first", eye_track_blind(&tr), 0);
    eye_track_add(&tr, 10, 0, T0);
    eye_track_add(&tr, 12, 0, T0 + 2 * MS);
    expect_int("track: a hidden sample is taken", eye_track_hide(&tr, T0 + 4 * MS), 1);
    expect_int("track: hidden empties the positions", tr.n, 0);
    expect_int("track: blind while hidden", eye_track_blind(&tr), 1);
    expect_near("track: no speed while hidden", eye_track_speed(&tr), 0.0, 1e-9);
    expect_int("track: an older visible sample after it is not taken",
               eye_track_add(&tr, 50, 0, T0 + 3 * MS), 0);
    expect_int("track: an older hidden one neither", eye_track_hide(&tr, T0 + 4 * MS), 0);
    expect_int("track: still hidden", tr.hidden, 1);
    expect_int("track: the first visible sample after it", eye_track_add(&tr, 300, 0, T0 + 300 * MS), 1);
    expect_int("track: not hidden any more", tr.hidden, 0);
    expect_int("track: still blind with one fresh position", eye_track_blind(&tr), 1);
    expect_int("track: the second visible sample", eye_track_add(&tr, 302, 0, T0 + 302 * MS), 1);
    expect_int("track: two fresh positions: not blind", eye_track_blind(&tr), 0);
    expect_near("track: the speed is from the fresh positions only (um/s)",
                eye_track_speed(&tr), 1000.0, 1e-6);
}

int main(void)
{
    test_model_drift();
    test_model_jump();
    test_track();
    test_track_stale();
    test_micro_profile();
    test_tremor();
    test_seed();
    test_wander();
    test_shake_lines();
    test_blink();
    if (failures != 0) {
        printf("%d test(s) failed\n", failures);
        return EXIT_FAILURE;
    }
    printf("all tests passed\n");
    return EXIT_SUCCESS;
}
