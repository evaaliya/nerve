#include "laser_proc.h"

#include "arm_model.h"
#include "signal_msg.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

void laser_init(struct laser_proc *lp, int64_t step_ns)
{
    memset(lp, 0, sizeof *lp);
    lp->start_seen_ns = -1;
    lp->step_ns = step_ns > 0 ? step_ns : 0;
}

void laser_spot_xy(int n, int *x_um, int *y_um)
{
    int i = n - 1;
    int row = i / LASER_GRID;
    int col = i % LASER_GRID;
    int mid = LASER_GRID / 2;

    *x_um = (col - mid) * LASER_SPACING_UM;
    *y_um = (mid - row) * LASER_SPACING_UM;
}

int laser_head_in_place(const struct arm_state *arm)
{
    double off = arm_eye_distance(arm->q) - ARM_TREAT_DISTANCE_M;

    return fabs(off) <= LASER_POSE_TOL_M && arm->speed == 0.0 && !arm->brake;
}

static int timer_closed(const struct arm_link_view *view)
{
    return view->urgent_issued_ns > 0 &&
           view->silent_issued_ns == view->urgent_issued_ns;
}

int laser_tracker_heard(const struct arm_link_view *view, int64_t now_ns)
{
    if (view->urgent_issued_ns <= 0 || timer_closed(view)) {
        return 0;
    }
    return now_ns - view->urgent_issued_ns < SIGNAL_DEADLINE_URGENT_NS;
}

int64_t laser_silent_close(const struct arm_link_view *view, int64_t now_ns,
                           int *by_timer)
{
    if (by_timer != NULL) {
        *by_timer = 0;
    }
    if (timer_closed(view)) {
        if (by_timer != NULL) {
            *by_timer = 1;
        }
        return view->silent_close_ns;
    }
    if (laser_tracker_heard(view, now_ns)) {
        return -1;
    }
    return now_ns;
}

double laser_expected_miss_um(const struct laser_proc *lp, int64_t now_ns)
{
    int64_t age;

    if (lp == NULL || lp->eye.n < 2) {
        return 0.0;
    }
    age = now_ns - lp->eye.issued_ns[0];
    if (age < 0) {
        age = 0;
    }
    /* Miss = eye speed x reaction time: the newest position's age plus the wait for the next. */
    return eye_track_speed(&lp->eye) * (double)(age + EYE_SAMPLE_NS) / 1e9;
}

int laser_eye_fast(const struct laser_proc *lp, int64_t now_ns)
{
    return laser_expected_miss_um(lp, now_ns) > (double)LASER_AIM_TOL_UM;
}

int laser_eye_blind(const struct laser_proc *lp)
{
    return lp != NULL && eye_track_blind(&lp->eye);
}

int laser_gate(const struct laser_proc *lp, const struct arm_link_view *view,
               const struct arm_state *arm, int64_t now_ns)
{
    return laser_head_in_place(arm) && !view->person_in && view->state_ok &&
           !laser_eye_blind(lp) && !laser_eye_fast(lp, now_ns) &&
           laser_tracker_heard(view, now_ns);
}

static int32_t round_um(double um)
{
    if (um >= 2147483647.0) {
        return INT32_MAX;
    }
    if (um <= -2147483648.0) {
        return INT32_MIN;
    }
    return (int32_t)(um < 0.0 ? um - 0.5 : um + 0.5);
}

/*
 * A pulse begins only if the tracker is still heard at the next step
 * and the shutter timer is not due before then.
 */
static int room_for_a_step(const struct laser_proc *lp,
                           const struct arm_link_view *view, int64_t now_ns)
{
    return laser_tracker_heard(view, now_ns + lp->step_ns + view->shutter_lead_ns);
}

static int64_t overlap(int64_t a0, int64_t a1, int64_t b0, int64_t b1)
{
    int64_t lo = a0 > b0 ? a0 : b0;
    int64_t hi = a1 < b1 ? a1 : b1;

    return hi > lo ? hi - lo : 0;
}

static void emit(struct laser_event *out, int cap, int *n,
                 const struct laser_event *ev)
{
    if (out != NULL && *n < cap) {
        out[*n] = *ev;
    }
    (*n)++;
}

/* The gate opened at now_ns: the laser is allowed to fire from then. */
static void allowed_open(struct laser_proc *lp, int64_t now_ns)
{
    lp->allowed_on = 1;
    lp->allowed_open_ns = now_ns;
}

/* The gate closed at end_ns; an empty interval is not kept. */
static void allowed_close(struct laser_proc *lp, int64_t end_ns)
{
    if (!lp->allowed_on) {
        return;
    }
    lp->allowed_on = 0;
    if (end_ns < lp->allowed_open_ns) {
        end_ns = lp->allowed_open_ns;
    }
    if (end_ns == lp->allowed_open_ns) {
        return;
    }
    if (lp->allowed_n >= LASER_ALLOWED_MAX) {
        lp->allowed_overflow = 1;
        return;
    }
    lp->allowed_start_ns[lp->allowed_n] = lp->allowed_open_ns;
    lp->allowed_end_ns[lp->allowed_n] = end_ns;
    lp->allowed_n++;
}

int64_t laser_allowed_between(const struct laser_proc *lp, int64_t from_ns,
                              int64_t to_ns)
{
    int64_t sum = 0;
    int i;

    if (lp == NULL) {
        return 0;
    }
    for (i = 0; i < lp->allowed_n; i++) {
        sum += overlap(from_ns, to_ns, lp->allowed_start_ns[i], lp->allowed_end_ns[i]);
    }
    if (lp->allowed_on) {
        sum += overlap(from_ns, to_ns, lp->allowed_open_ns, to_ns);
    }
    return sum;
}

static int aim_keep(struct laser_proc *lp, int i, int64_t t_ns, int32_t x,
                    int32_t y)
{
    int k = lp->aim_n[i];

    if (k >= LASER_AIM_UPDATES_MAX) {
        lp->aim_overflow++;
        return -1;
    }
    lp->aim_t_ns[i][k] = t_ns;
    lp->aim_ux_um[i][k] = x;
    lp->aim_uy_um[i][k] = y;
    lp->aim_n[i] = k + 1;
    return 0;
}

int laser_aim_note(struct laser_proc *lp, int64_t t_ns, int32_t x_um,
                   int32_t y_um)
{
    if (lp == NULL || lp->phase == LASER_IDLE) {
        return 1;
    }
    if (lp->pulse_on && t_ns >= lp->pulse_start_ns &&
        t_ns < lp->pulse_start_ns + LASER_PULSE_NS) {
        return aim_keep(lp, lp->next, t_ns, x_um, y_um);
    }
    /* An update the model thread took after its pulse had ended. */
    if (lp->have_last && lp->next > 0 && t_ns >= lp->last_start_ns &&
        t_ns < lp->last_end_ns) {
        return aim_keep(lp, lp->next - 1, t_ns, x_um, y_um);
    }
    return 1;
}

/* The model step sets the aim again: the spot plus the eye predicted now. */
static void aim_step(struct laser_proc *lp, int64_t now_ns)
{
    double ax;
    double ay;

    eye_track_predict(&lp->eye, now_ns, &ax, &ay);
    (void)aim_keep(lp, lp->next, now_ns, round_um(ax), round_um(ay));
}

/* The open pulse ends at end_ns; full when it ran its whole length. */
static void end_pulse(struct laser_proc *lp, int64_t end_ns, int full)
{
    int i = lp->next;

    lp->pulse_on = 0;
    lp->last_start_ns = lp->pulse_start_ns;
    lp->last_end_ns = end_ns < lp->pulse_start_ns ? lp->pulse_start_ns : end_ns;
    lp->have_last = 1;
    lp->spot_state[i] = full ? LASER_SPOT_FULL : LASER_SPOT_CUT;
    lp->spot_start_ns[i] = lp->last_start_ns;
    lp->spot_end_ns[i] = lp->last_end_ns;
    if (full) {
        lp->full++;
    } else {
        lp->cut++;
    }
    /* A cut spot is not fired again: a double dose is worse than a gap. */
    lp->next++;
}

static void start(struct laser_proc *lp, const struct arm_link_view *view,
                  int64_t now_ns)
{
    int64_t seen = view->laser_start_ns;

    laser_init(lp, lp->step_ns);
    lp->start_seen_ns = seen;
    lp->phase = LASER_RUNNING;
    lp->started_ns = now_ns;
    lp->last_person = view->person_in;
    lp->last_state_ok = view->state_ok;
    lp->last_heard = laser_tracker_heard(view, now_ns);
}

int laser_update(struct laser_proc *lp, const struct arm_link_view *view,
                 const struct arm_state *arm, int64_t now_ns,
                 struct laser_event *out, int cap)
{
    struct laser_event ev;
    int n = 0;
    int eye_now;
    int state_now;
    int64_t close_ns = INT64_MAX;
    int heard;
    int silent_now;
    int by_timer = 0;
    int64_t silent_ns = -1;
    int gate_now;
    int fast;
    int fast_now;
    int64_t fast_ns = -1;
    int blind;
    int blind_now;
    int64_t blind_ns = -1;

    /* A failed read of the target (seq 0) says nothing about the laser. */
    if (view->target_seq != 0) {
        if (view->laser_on && view->laser_start_ns != lp->start_seen_ns &&
            lp->phase != LASER_RUNNING) {
            start(lp, view, now_ns);
            memset(&ev, 0, sizeof ev);
            ev.kind = LASER_EV_START;
            emit(out, cap, &n, &ev);
        } else if (!view->laser_on && lp->phase == LASER_RUNNING) {
            if (lp->pulse_on) {
                end_pulse(lp, now_ns, 0);
            }
            allowed_close(lp, now_ns);
            memset(&ev, 0, sizeof ev);
            ev.kind = LASER_EV_ABORT;
            ev.spot = lp->next + 1;
            emit(out, cap, &n, &ev);
            lp->phase = LASER_DONE;
            lp->done_ns = now_ns;
        }
    }
    if (lp->phase != LASER_RUNNING) {
        return n;
    }
    /* A track the receive thread kept busy this step stays as it was. */
    if (view->eye_ok) {
        lp->eye = view->eye;
        lp->eye_arrived_ns = view->eye_arrived_ns;
    }

    /*
     * The shutter closes when the receive thread saw the change, not at
     * this step: the same time the arm brake uses.
     */
    eye_now = view->person_in && !lp->last_person;
    state_now = !view->state_ok && lp->last_state_ok;
    lp->last_person = view->person_in;
    lp->last_state_ok = view->state_ok;
    if (eye_now) {
        close_ns = view->person_since_ns;
    }
    if (state_now && view->state_since_ns < close_ns) {
        close_ns = view->state_since_ns;
    }
    heard = laser_tracker_heard(view, now_ns);
    silent_now = !heard && lp->last_heard;
    lp->last_heard = heard;
    if (silent_now) {
        silent_ns = laser_silent_close(view, now_ns, &by_timer);
        if (silent_ns < 0 || silent_ns > now_ns) {
            silent_ns = now_ns;
        }
        if (silent_ns < close_ns) {
            close_ns = silent_ns;
        }
    }
    /*
     * The gate closes when the position that showed the miss arrived; if
     * the miss was within the limit then and grew with the age, at this step.
     */
    fast = laser_eye_fast(lp, now_ns);
    fast_now = fast && !lp->last_fast;
    lp->last_fast = fast;
    if (fast_now) {
        fast_ns = lp->eye_arrived_ns;
        if (fast_ns <= 0 || fast_ns > now_ns || !laser_eye_fast(lp, fast_ns)) {
            fast_ns = now_ns;
        }
        if (fast_ns < close_ns) {
            close_ns = fast_ns;
        }
    }
    /* A blink closes the gate when the sample that told it arrived. */
    blind = laser_eye_blind(lp);
    blind_now = blind && !lp->last_blind;
    lp->last_blind = blind;
    if (blind_now) {
        blind_ns = lp->eye_arrived_ns;
        if (blind_ns <= 0 || blind_ns > now_ns) {
            blind_ns = now_ns;
        }
        if (blind_ns < close_ns) {
            close_ns = blind_ns;
        }
    }
    /*
     * The laser stops being allowed when the shutter closed: at the
     * receive or timer thread's time when that is known (the same time
     * a cut pulse ends at), else now.
     */
    gate_now = laser_gate(lp, view, arm, now_ns);
    if (lp->allowed_on && !gate_now) {
        allowed_close(lp, close_ns != INT64_MAX ? close_ns : now_ns);
    }
    /* A pulse that ended before the shutter closed was delivered whole. */
    if (lp->pulse_on) {
        int64_t end = lp->pulse_start_ns + LASER_PULSE_NS;

        if (end <= now_ns && end <= close_ns) {
            int spot = lp->next + 1;

            end_pulse(lp, end, 1);
            memset(&ev, 0, sizeof ev);
            ev.kind = LASER_EV_FIRED;
            ev.spot = spot;
            emit(out, cap, &n, &ev);
        }
    }
    if (eye_now) {
        int64_t t_close = view->person_since_ns;
        int64_t moved = view->event_ns;
        int64_t exposure = 0;

        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_EYE;
        ev.close_ns = t_close;
        ev.moved_ns = moved;
        ev.issued_ns = view->stop_issued_ns;
        ev.allowed_ns = laser_allowed_between(lp, moved, t_close);
        if (ev.allowed_ns > lp->max_allowed_ns) {
            lp->max_allowed_ns = ev.allowed_ns;
        }
        if (lp->have_last) {
            exposure += overlap(moved, t_close, lp->last_start_ns, lp->last_end_ns);
        }
        if (lp->pulse_on) {
            exposure += overlap(moved, t_close, lp->pulse_start_ns, t_close);
            ev.cut = 1;
            ev.spot = lp->next + 1;
            end_pulse(lp, t_close, 0);
        } else {
            ev.spot = lp->next + 1;
        }
        ev.exposure_ns = exposure;
        lp->eye_events++;
        if (exposure > lp->max_exposure_ns) {
            lp->max_exposure_ns = exposure;
        }
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    if (state_now) {
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_HELD;
        ev.spot = lp->next + 1;
        if (lp->pulse_on) {
            ev.cut = 1;
            end_pulse(lp, view->state_since_ns, 0);
        }
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    if (silent_now) {
        /* Closed when the shutter timer fired, or at this step without it. */
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_SILENT;
        ev.spot = lp->next + 1;
        ev.age_ns = silent_ns - view->urgent_issued_ns;
        ev.by_timer = by_timer;
        if (lp->pulse_on) {
            ev.cut = 1;
            end_pulse(lp, silent_ns, 0);
        }
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    if (fast_now) {
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_FAST;
        ev.spot = lp->next + 1;
        ev.close_ns = fast_ns;
        ev.speed_um_s = (int64_t)(eye_track_speed(&lp->eye) + 0.5);
        ev.miss_um = laser_expected_miss_um(lp, fast_ns);
        if (lp->pulse_on) {
            ev.cut = 1;
            end_pulse(lp, fast_ns, 0);
        }
        lp->fast_closes++;
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    if (blind_now) {
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_BLINK;
        ev.spot = lp->next + 1;
        ev.close_ns = blind_ns;
        if (lp->pulse_on) {
            ev.cut = 1;
            end_pulse(lp, blind_ns, 0);
        }
        lp->blink_closes++;
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    if (lp->pulse_on && !laser_gate(lp, view, arm, now_ns)) {
        /* Neither the eye nor the state: the head left its place. */
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_PLACE;
        ev.spot = lp->next + 1;
        ev.cut = 1;
        end_pulse(lp, now_ns, 0);
        lp->held = 1;
        emit(out, cap, &n, &ev);
    }
    /* A pulse that goes on gets the aim of this step. */
    if (lp->pulse_on && lp->pulse_start_ns < now_ns) {
        aim_step(lp, now_ns);
    }
    if (!lp->pulse_on && lp->next < LASER_SPOTS && laser_gate(lp, view, arm, now_ns) &&
        room_for_a_step(lp, view, now_ns) &&
        (!lp->have_last || now_ns - lp->last_end_ns >= LASER_GAP_NS)) {
        int i = lp->next;
        double ax;
        double ay;

        lp->pulse_on = 1;
        lp->pulse_start_ns = now_ns;
        /* The scanner aims at the spot plus the eye as predicted now. */
        eye_track_predict(&lp->eye, now_ns, &ax, &ay);
        lp->aim_x_um[i] = round_um(ax);
        lp->aim_y_um[i] = round_um(ay);
        (void)aim_keep(lp, i, now_ns, lp->aim_x_um[i], lp->aim_y_um[i]);
        lp->pulses[i]++;
        if (lp->pulses[i] > 1) {
            lp->twice++;
        }
        /* The gate makes these 0; they are counted so the protocol shows it. */
        if (view->person_in) {
            lp->while_eye_moved++;
        }
        if (!view->state_ok) {
            lp->while_state_bad++;
        }
        if (laser_eye_fast(lp, now_ns)) {
            lp->while_fast++;
        }
        if (laser_eye_blind(lp)) {
            lp->while_blind++;
        }
        if (lp->held) {
            lp->held = 0;
            memset(&ev, 0, sizeof ev);
            ev.kind = LASER_EV_RESUMED;
            ev.spot = i + 1;
            ev.start_ns = now_ns;
            if (lp->eye.n > 0) {
                ev.eye_issued_ns = lp->eye.issued_ns[0];
                ev.eye_arrived_ns = lp->eye_arrived_ns;
            }
            emit(out, cap, &n, &ev);
        }
    }
    if (gate_now && !lp->allowed_on && lp->next < LASER_SPOTS) {
        allowed_open(lp, now_ns);
    }
    if (!lp->pulse_on && lp->next >= LASER_SPOTS) {
        allowed_close(lp, now_ns);
        lp->phase = LASER_DONE;
        lp->done_ns = now_ns;
        memset(&ev, 0, sizeof ev);
        ev.kind = LASER_EV_DONE;
        emit(out, cap, &n, &ev);
    }
    return n < cap ? n : cap;
}

static double ms(int64_t ns)
{
    return (double)ns / 1e6;
}

int laser_pulse_line(const struct laser_proc *lp, char *buf, size_t cap)
{
    size_t used;
    int w;
    int i;

    if (lp == NULL || buf == NULL || cap == 0) {
        return -1;
    }
    w = snprintf(buf, cap, "sink: laser pulses limit_ns %lld",
                 (long long)SIGNAL_DEADLINE_URGENT_NS);
    if (w < 0 || (size_t)w >= cap) {
        return -1;
    }
    used = (size_t)w;
    for (i = 0; i < LASER_SPOTS; i++) {
        if (lp->pulses[i] == 0) {
            continue;
        }
        w = snprintf(buf + used, cap - used, " %02d:%lld-%lld", i + 1,
                     (long long)lp->spot_start_ns[i], (long long)lp->spot_end_ns[i]);
        if (w < 0 || (size_t)w >= cap - used) {
            return -1;
        }
        used += (size_t)w;
    }
    if (used + 2 > cap) {
        return -1;
    }
    buf[used++] = '\n';
    buf[used] = '\0';
    return (int)used;
}

int laser_aim_line(const struct laser_proc *lp, int n, char *buf, size_t cap)
{
    int order[LASER_AIM_UPDATES_MAX];
    size_t used;
    int i;
    int k;
    int w;

    if (lp == NULL || buf == NULL || cap == 0 || n < 1 || n > LASER_SPOTS) {
        return -1;
    }
    i = n - 1;
    if (lp->pulses[i] == 0) {
        buf[0] = '\0';
        return 0;
    }
    /* Two threads make updates; the step function needs them in time order. */
    for (k = 0; k < lp->aim_n[i]; k++) {
        int j = k;

        while (j > 0 && lp->aim_t_ns[i][order[j - 1]] > lp->aim_t_ns[i][k]) {
            order[j] = order[j - 1];
            j--;
        }
        order[j] = k;
    }
    w = snprintf(buf, cap, "sink: laser aim %02d:", n);
    if (w < 0 || (size_t)w >= cap) {
        return -1;
    }
    used = (size_t)w;
    for (k = 0; k < lp->aim_n[i]; k++) {
        int j = order[k];

        w = snprintf(buf + used, cap - used, " %lld:%ld,%ld",
                     (long long)lp->aim_t_ns[i][j], (long)lp->aim_ux_um[i][j],
                     (long)lp->aim_uy_um[i][j]);
        if (w < 0 || (size_t)w >= cap - used) {
            return -1;
        }
        used += (size_t)w;
    }
    if (used + 2 > cap) {
        return -1;
    }
    buf[used++] = '\n';
    buf[used] = '\0';
    return (int)used;
}

int laser_allowed_line(const struct laser_proc *lp, char *buf, size_t cap)
{
    size_t used;
    int w;
    int i;

    if (lp == NULL || buf == NULL || cap == 0) {
        return -1;
    }
    w = snprintf(buf, cap, "sink: laser allowed limit_ns %lld",
                 (long long)SIGNAL_DEADLINE_URGENT_NS);
    if (w < 0 || (size_t)w >= cap) {
        return -1;
    }
    used = (size_t)w;
    for (i = 0; i < lp->allowed_n; i++) {
        w = snprintf(buf + used, cap - used, " %d:%lld-%lld", i + 1,
                     (long long)lp->allowed_start_ns[i],
                     (long long)lp->allowed_end_ns[i]);
        if (w < 0 || (size_t)w >= cap - used) {
            return -1;
        }
        used += (size_t)w;
    }
    if (lp->allowed_overflow) {
        w = snprintf(buf + used, cap - used, " overflow");
        if (w < 0 || (size_t)w >= cap - used) {
            return -1;
        }
        used += (size_t)w;
    }
    if (used + 2 > cap) {
        return -1;
    }
    buf[used++] = '\n';
    buf[used] = '\0';
    return (int)used;
}

int laser_event_line(const struct laser_proc *lp, const struct laser_event *ev,
                     char *buf, size_t cap)
{
    double limit = ms(SIGNAL_DEADLINE_URGENT_NS);
    int x;
    int y;
    int w = -1;

    if (lp == NULL || ev == NULL || buf == NULL || cap == 0) {
        return -1;
    }
    switch (ev->kind) {
    case LASER_EV_START:
        w = snprintf(buf, cap,
                     "sink: laser started: %d spots, %d x %d, %d um apart, "
                     "pulse %.0f ms, pause %.0f ms\n",
                     LASER_SPOTS, LASER_GRID, LASER_GRID, LASER_SPACING_UM,
                     ms(LASER_PULSE_NS), ms(LASER_GAP_NS));
        break;
    case LASER_EV_FIRED:
        laser_spot_xy(ev->spot, &x, &y);
        w = snprintf(buf, cap, "sink: laser spot %02d fired (x %d um, y %d um)\n",
                     ev->spot, x, y);
        break;
    case LASER_EV_EYE:
        if (ev->cut) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed during spot %02d: eye moved, "
                         "exposure after the move %.1f ms (limit %.0f ms)\n",
                         ev->spot, ms(ev->exposure_ns), limit);
        } else if (ev->exposure_ns > 0) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed after spot %02d: eye moved, "
                         "exposure after the move %.1f ms (limit %.0f ms)\n",
                         ev->spot - 1, ms(ev->exposure_ns), limit);
        } else {
            w = snprintf(buf, cap,
                         "sink: laser eye moved before spot %02d: shutter was "
                         "already closed, exposure after the move 0.0 ms "
                         "(limit %.0f ms)\n",
                         ev->spot, limit);
        }
        if (w >= 0 && (size_t)w < cap) {
            int w2 = snprintf(buf + w, cap - (size_t)w,
                              "sink: laser eye moved: URGENT issued\u2192arrived "
                              "%.1f ms, shutter forbidden %.1f ms after the move "
                              "(limit %.0f ms)\n",
                              ms(ev->close_ns - ev->issued_ns), ms(ev->allowed_ns),
                              limit);

            w = w2 < 0 ? -1 : w + w2;
        }
        break;
    case LASER_EV_HELD:
        if (ev->cut) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed during spot %02d: network "
                         "not normal\nsink: laser held: network not normal\n",
                         ev->spot);
        } else {
            w = snprintf(buf, cap, "sink: laser held: network not normal\n");
        }
        break;
    case LASER_EV_PLACE:
        w = snprintf(buf, cap,
                     "sink: laser shutter closed during spot %02d: the head left "
                     "its place\n",
                     ev->spot);
        break;
    case LASER_EV_SILENT:
        if (ev->cut) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed during spot %02d: no word "
                         "from the eye tracker for %.1f ms (limit %.0f ms), "
                         "closed by the %s\n"
                         "sink: laser held: no word from the eye tracker\n",
                         ev->spot, ms(ev->age_ns), limit,
                         ev->by_timer ? "shutter timer" : "model step");
        } else {
            w = snprintf(buf, cap,
                         "sink: laser held before spot %02d: no word from the "
                         "eye tracker for %.1f ms (limit %.0f ms), closed by "
                         "the %s\n",
                         ev->spot, ms(ev->age_ns), limit,
                         ev->by_timer ? "shutter timer" : "model step");
        }
        break;
    case LASER_EV_FAST:
        if (ev->cut) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed during spot %02d: eye moving "
                         "fast, expected miss %.1f um (limit %d um), %lld um/s\n"
                         "sink: laser held: eye moving fast\n",
                         ev->spot, ev->miss_um, LASER_AIM_TOL_UM,
                         (long long)ev->speed_um_s);
        } else {
            w = snprintf(buf, cap,
                         "sink: laser held before spot %02d: eye moving fast, "
                         "expected miss %.1f um (limit %d um), %lld um/s\n",
                         ev->spot, ev->miss_um, LASER_AIM_TOL_UM,
                         (long long)ev->speed_um_s);
        }
        break;
    case LASER_EV_BLINK:
        if (ev->cut) {
            w = snprintf(buf, cap,
                         "sink: laser shutter closed during spot %02d: eye not "
                         "visible (blink)\n"
                         "sink: laser held: eye not visible (blink)\n"
                         "sink: laser blink closed_ns %lld\n",
                         ev->spot, (long long)ev->close_ns);
        } else {
            w = snprintf(buf, cap,
                         "sink: laser held before spot %02d: eye not visible "
                         "(blink)\n"
                         "sink: laser blink closed_ns %lld\n",
                         ev->spot, (long long)ev->close_ns);
        }
        break;
    case LASER_EV_RESUMED:
        w = snprintf(buf, cap,
                     "sink: laser resumed at spot %02d\n"
                     "sink: laser first pulse after the hold: spot %02d at_ns %lld, "
                     "newest eye sample issued_ns %lld arrived_ns %lld\n",
                     ev->spot, ev->spot, (long long)ev->start_ns,
                     (long long)ev->eye_issued_ns, (long long)ev->eye_arrived_ns);
        break;
    case LASER_EV_ABORT:
        w = snprintf(buf, cap,
                     "sink: laser stopped before spot %02d: the arm was sent "
                     "elsewhere; %d full, %d cut\n",
                     ev->spot, lp->full, lp->cut);
        break;
    case LASER_EV_DONE: {
        char twice[32];
        char eye[48];
        char state[64];
        char blink[64];
        char exposure[96];

        if (lp->twice == 0) {
            snprintf(twice, sizeof twice, "none twice");
        } else {
            snprintf(twice, sizeof twice, "%d twice", lp->twice);
        }
        if (lp->while_eye_moved == 0) {
            snprintf(eye, sizeof eye, "none while the eye moved");
        } else {
            snprintf(eye, sizeof eye, "%d while the eye moved", lp->while_eye_moved);
        }
        state[0] = '\0';
        if (lp->while_state_bad != 0) {
            snprintf(state, sizeof state, ", %d while the network was not normal",
                     lp->while_state_bad);
        }
        /* Said only when a blink came, so a run without one reads as before. */
        blink[0] = '\0';
        if (lp->blink_closes > 0 && lp->while_blind == 0) {
            snprintf(blink, sizeof blink, ", none while the eye was not visible");
        } else if (lp->blink_closes > 0 || lp->while_blind > 0) {
            snprintf(blink, sizeof blink, ", %d while the eye was not visible",
                     lp->while_blind);
        }
        if (lp->eye_events == 0) {
            snprintf(exposure, sizeof exposure, "no eye movement reached the sink");
        } else {
            snprintf(exposure, sizeof exposure,
                     "max exposure after a move %.1f ms (limit %.0f ms)",
                     ms(lp->max_exposure_ns), limit);
        }
        w = snprintf(buf, cap,
                     "sink: laser done: %d spots, %d full, %d cut, %s, %s%s%s; %s\n",
                     LASER_SPOTS, lp->full, lp->cut, twice, eye, state, blink,
                     exposure);
        break;
    }
    default:
        return -1;
    }
    if (w < 0 || (size_t)w >= cap) {
        return -1;
    }
    return w;
}
