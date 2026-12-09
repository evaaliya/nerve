#include "eye_model.h"
#include "eye_track.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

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

int main(void)
{
    test_model_drift();
    test_model_jump();
    test_track();
    if (failures != 0) {
        printf("%d test(s) failed\n", failures);
        return EXIT_FAILURE;
    }
    printf("all tests passed\n");
    return EXIT_SUCCESS;
}
