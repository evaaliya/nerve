#include "source_ctl.h"

#include "arm_model.h"

#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void source_ctl_init(struct source_control *ctl, int live)
{
    if (ctl == NULL) {
        return;
    }
    memset(ctl, 0, sizeof *ctl);
    ctl->live = live ? 1 : 0;
    ctl->urgent_on = 1;
    eye_model_init(&ctl->eye);
}

/* Two numbers after a prefix, nothing else. 0 when both parse. */
static int two_doubles(const char *text, double *a, double *b)
{
    char *end;

    errno = 0;
    *a = strtod(text, &end);
    if (end == text || errno != 0 || (*end != ' ' && *end != '\t')) {
        return -1;
    }
    text = end;
    *b = strtod(text, &end);
    if (end == text || errno != 0) {
        return -1;
    }
    while (*end == ' ' || *end == '\t') {
        end++;
    }
    return *end == '\0' ? 0 : -1;
}

static int two_ints(const char *text, long *a, long *b)
{
    char *end;

    errno = 0;
    *a = strtol(text, &end, 10);
    if (end == text || errno != 0 || (*end != ' ' && *end != '\t')) {
        return -1;
    }
    text = end;
    *b = strtol(text, &end, 10);
    if (end == text || errno != 0) {
        return -1;
    }
    while (*end == ' ' || *end == '\t') {
        end++;
    }
    return *end == '\0' ? 0 : -1;
}

static int copy_command(const char *text, char *out, size_t cap, int *empty)
{
    const char *start;
    const char *end;
    size_t n;

    *empty = 0;
    if (text == NULL) {
        *empty = 1;
        return -1;
    }
    start = text;
    while (*start == ' ' || *start == '\t' || *start == '\r' || *start == '\n') {
        start++;
    }
    end = start + strlen(start);
    while (end > start &&
           (end[-1] == ' ' || end[-1] == '\t' || end[-1] == '\r' ||
            end[-1] == '\n')) {
        end--;
    }
    n = (size_t)(end - start);
    if (n == 0) {
        *empty = 1;
        return -1;
    }
    if (n >= cap) {
        return -1;
    }
    memcpy(out, start, n);
    out[n] = '\0';
    return 0;
}

int source_ctl_apply(struct source_control *ctl, const char *text)
{
    return source_ctl_apply_at(ctl, text, 0);
}

int source_ctl_apply_at(struct source_control *ctl, const char *text,
                        int64_t now_ns)
{
    char cmd[64];
    int empty = 0;

    if (ctl == NULL) {
        return -1;
    }
    if (copy_command(text, cmd, sizeof cmd, &empty) != 0) {
        snprintf(ctl->error, sizeof ctl->error,
                 empty ? "unknown command" : "command too long");
        return -1;
    }
    if (!ctl->live) {
        snprintf(ctl->error, sizeof ctl->error, "counted burst ignores commands");
        return -1;
    }
    /* The eye tracker is the zone sensor of the treatment: same branch. */
    if (strcmp(cmd, "eye moved") == 0) {
        snprintf(cmd, sizeof cmd, "person in");
    } else if (strcmp(cmd, "eye steady") == 0) {
        snprintf(cmd, sizeof cmd, "person out");
    }
    if (strcmp(cmd, "flood on") == 0) {
        ctl->flood = 1;
    } else if (strcmp(cmd, "flood off") == 0) {
        ctl->flood = 0;
    } else if (strcmp(cmd, "urgent off") == 0 || strcmp(cmd, "mute") == 0) {
        ctl->urgent_on = 0;
    } else if (strcmp(cmd, "urgent on") == 0 || strcmp(cmd, "restore") == 0) {
        ctl->urgent_on = 1;
    } else if (strcmp(cmd, "stop") == 0) {
        if (!ctl->stop) {
            ctl->stop_ns = now_ns;
        }
        ctl->stop = 1;
    } else if (strcmp(cmd, "eye drift") == 0 || strncmp(cmd, "eye drift ", 10) == 0) {
        double v;
        double a;

        if (cmd[9] == '\0' || two_doubles(cmd + 10, &v, &a) != 0 ||
            eye_model_set_drift(&ctl->eye, v, a) != 0) {
            snprintf(ctl->error, sizeof ctl->error,
                     "eye drift needs <um_per_s 0..%.0f> <angle_deg>",
                     EYE_DRIFT_MAX_UM_S);
            return -1;
        }
    } else if (strcmp(cmd, "eye jump") == 0 || strncmp(cmd, "eye jump ", 9) == 0) {
        long dx;
        long dy;

        if (cmd[8] == '\0' || two_ints(cmd + 9, &dx, &dy) != 0 || dx < INT32_MIN || dx > INT32_MAX ||
            dy < INT32_MIN || dy > INT32_MAX ||
            eye_model_set_jump(&ctl->eye, (int32_t)dx, (int32_t)dy) != 0) {
            snprintf(ctl->error, sizeof ctl->error,
                     "eye jump needs <dx_um> <dy_um>, each within %d",
                     EYE_JUMP_MAX_UM);
            return -1;
        }
    } else if (strcmp(cmd, "eye shake off") == 0) {
        if (eye_model_shake_off(&ctl->eye, now_ns) != 0) {
            snprintf(ctl->error, sizeof ctl->error, "the eye is not shaking");
            return -1;
        }
    } else if (strcmp(cmd, "eye blink") == 0 || strncmp(cmd, "eye blink ", 10) == 0) {
        char *end = NULL;
        long ms = 0;
        int ok = cmd[9] != '\0' && cmd[10] >= '0' && cmd[10] <= '9';

        if (ok) {
            errno = 0;
            ms = strtol(cmd + 10, &end, 10);
            ok = errno == 0 && end != NULL && *end == '\0' && ms >= 1 &&
                 ms <= EYE_BLINK_CMD_MAX_MS;
        }
        if (!ok) {
            snprintf(ctl->error, sizeof ctl->error, "eye blink needs <ms 1..%d>",
                     EYE_BLINK_CMD_MAX_MS);
            return -1;
        }
        if (eye_model_blink(&ctl->eye, now_ns, ms) != 0) {
            snprintf(ctl->error, sizeof ctl->error,
                     ctl->eye.started ? "the eye is already blinking"
                                      : "eye blink needs laser start first");
            return -1;
        }
    } else if (strcmp(cmd, "eye shake") == 0 || strncmp(cmd, "eye shake ", 10) == 0) {
        char *end = NULL;
        unsigned long seed = 0;
        int blink = 0;
        int ok = cmd[9] != '\0' && cmd[10] >= '0' && cmd[10] <= '9';

        if (ok) {
            errno = 0;
            seed = strtoul(cmd + 10, &end, 10);
            if (end != NULL && strcmp(end, " blink") == 0) {
                blink = 1;
                end += 6;
            }
            ok = errno == 0 && end != NULL && *end == '\0' && seed <= UINT32_MAX;
        }
        if (!ok) {
            snprintf(ctl->error, sizeof ctl->error,
                     "eye shake needs <seed 0..%lu> [blink] or off",
                     (unsigned long)UINT32_MAX);
            return -1;
        }
        if ((blink ? eye_model_shake_blink(&ctl->eye, (uint32_t)seed, now_ns)
                   : eye_model_shake(&ctl->eye, (uint32_t)seed, now_ns)) != 0) {
            snprintf(ctl->error, sizeof ctl->error,
                     ctl->eye.started ? "the eye is already shaking"
                                      : "eye shake needs laser start first");
            return -1;
        }
    } else if (strcmp(cmd, "person in") == 0) {
        if (!ctl->person_in) {
            ctl->person_in = 1;
            ctl->person_event_ns = now_ns;
            ctl->wake |= SOURCE_WAKE_URGENT;
            (void)eye_model_eye_moved(&ctl->eye, now_ns);
        }
    } else if (strcmp(cmd, "person out") == 0) {
        if (ctl->person_in) {
            ctl->person_in = 0;
            ctl->person_event_ns = now_ns;
            ctl->wake |= SOURCE_WAKE_URGENT;
        }
    } else if (strcmp(cmd, "person plan") == 0) {
        /* The zone sensor issues "person in" at the planned point. */
        if (ctl->person_in) {
            snprintf(ctl->error, sizeof ctl->error, "person already in");
            return -1;
        }
        ctl->wake |= SOURCE_WAKE_PLAN;
    } else if (strcmp(cmd, "arm eye") == 0) {
        ctl->arm_plan = SOURCE_ARM_EYE;
        ctl->laser_on = 0;
        ctl->wake |= SOURCE_WAKE_COMMAND;
    } else if (strcmp(cmd, "arm home") == 0) {
        ctl->arm_plan = SOURCE_ARM_HOME;
        ctl->laser_on = 0;
        ctl->wake |= SOURCE_WAKE_COMMAND;
    } else if (strcmp(cmd, "arm cycle") == 0) {
        ctl->arm_plan = SOURCE_ARM_CYCLE;
        ctl->cycle_to_eye = 1;
        ctl->laser_on = 0;
        ctl->wake |= SOURCE_WAKE_COMMAND;
    } else if (strcmp(cmd, "arm treat") == 0) {
        ctl->arm_plan = SOURCE_ARM_TREAT;
        ctl->laser_on = 0;
        ctl->wake |= SOURCE_WAKE_COMMAND;
    } else if (strcmp(cmd, "laser start") == 0) {
        if (ctl->arm_plan != SOURCE_ARM_TREAT) {
            snprintf(ctl->error, sizeof ctl->error,
                     "laser needs the arm in treatment (arm treat)");
            return -1;
        }
        if (ctl->laser_on) {
            snprintf(ctl->error, sizeof ctl->error, "laser already running");
            return -1;
        }
        ctl->laser_on = 1;
        ctl->laser_start_ns = now_ns;
        eye_model_start(&ctl->eye, now_ns);
        ctl->wake |= SOURCE_WAKE_COMMAND;
    } else {
        snprintf(ctl->error, sizeof ctl->error, "unknown command");
        return -1;
    }
    ctl->error[0] = '\0';
    return 0;
}

void source_ctl_note_issued(struct source_control *ctl, uint32_t class_id)
{
    if (ctl == NULL) {
        return;
    }
    if (class_id == SIGNAL_CLASS_URGENT) {
        ctl->issued_urgent++;
    } else if (class_id == SIGNAL_CLASS_COMMAND) {
        ctl->issued_command++;
    } else if (class_id == SIGNAL_CLASS_BACKGROUND) {
        ctl->issued_background++;
    }
}

int source_ctl_status(const struct source_control *ctl, char *buf, size_t cap)
{
    const char *mode;
    int wrote;

    if (ctl == NULL || buf == NULL || cap == 0) {
        return -1;
    }
    if (ctl->flood && !ctl->urgent_on) {
        mode = "flood+mute";
    } else if (ctl->flood) {
        mode = "flood";
    } else if (!ctl->urgent_on) {
        mode = "mute";
    } else {
        mode = "normal";
    }
    wrote = snprintf(buf, cap,
                     "emission %s\n"
                     "mode %s\n"
                     "flood %s\n"
                     "urgent %s\n"
                     "stop %s\n"
                     "person %s\n"
                     "arm %s\n"
                     "issued URGENT %llu\n"
                     "issued COMMAND %llu\n"
                     "issued BACKGROUND %llu\n"
                     "error %s\n",
                     ctl->live ? "live" : "burst",
                     mode,
                     ctl->flood ? "on" : "off",
                     ctl->urgent_on ? "on" : "off",
                     ctl->stop ? "yes" : "no",
                     ctl->person_in ? "in" : "out",
                     ctl->arm_plan == SOURCE_ARM_EYE     ? "eye"
                     : ctl->arm_plan == SOURCE_ARM_CYCLE ? "cycle"
                     : ctl->arm_plan == SOURCE_ARM_TREAT ? "treat"
                                                         : "home",
                     (unsigned long long)ctl->issued_urgent,
                     (unsigned long long)ctl->issued_command,
                     (unsigned long long)ctl->issued_background,
                     ctl->error[0] != '\0' ? ctl->error : "none");
    if (wrote < 0 || (size_t)wrote >= cap) {
        return -1;
    }
    return wrote;
}

static int64_t add_period(int64_t now_ns, int64_t period_ns)
{
    if (period_ns < 0) {
        return now_ns;
    }
    if (now_ns > INT64_MAX - period_ns) {
        return INT64_MAX;
    }
    return now_ns + period_ns;
}

static int64_t period_of(uint32_t class_id)
{
    switch (class_id) {
    case SIGNAL_CLASS_URGENT:
        return SOURCE_URGENT_PERIOD_NS;
    case SIGNAL_CLASS_COMMAND:
        return SOURCE_COMMAND_PERIOD_NS;
    case SIGNAL_CLASS_BACKGROUND:
        return SOURCE_BACKGROUND_PERIOD_NS;
    default:
        return 0;
    }
}

static int32_t to_mrad(double rad)
{
    double m = rad * 1000.0;

    return (int32_t)(m < 0.0 ? m - 0.5 : m + 0.5);
}

void source_ctl_arm_payload(struct source_control *ctl, uint32_t class_id,
                            struct signal_arm *out)
{
    int to_eye;

    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof *out);
    if (ctl == NULL) {
        return;
    }
    if (class_id == SIGNAL_CLASS_URGENT) {
        if (ctl->person_in) {
            out->flags = SIGNAL_ARM_PERSON_IN;
        }
        if (ctl->laser_on) {
            out->flags |= SIGNAL_ARM_EYE;
        }
        out->event_ns = ctl->person_event_ns;
        return;
    }
    if (class_id != SIGNAL_CLASS_COMMAND) {
        return;
    }
    if (ctl->arm_plan == SOURCE_ARM_CYCLE) {
        to_eye = ctl->cycle_to_eye;
        ctl->cycle_to_eye = !ctl->cycle_to_eye;
    } else {
        to_eye = ctl->arm_plan == SOURCE_ARM_EYE;
    }
    out->flags = SIGNAL_ARM_TARGET;
    if (ctl->arm_plan == SOURCE_ARM_TREAT) {
        double q[ARM_JOINTS];

        arm_treat_pose(q);
        out->joint_mrad[0] = to_mrad(q[0]);
        out->joint_mrad[1] = to_mrad(q[1]);
        out->joint_mrad[2] = to_mrad(q[2]);
        if (ctl->laser_on) {
            out->flags |= SIGNAL_ARM_LASER;
            out->event_ns = ctl->laser_start_ns;
        }
        return;
    }
    if (to_eye) {
        out->joint_mrad[0] = to_mrad(ARM_EYE_Q1);
        out->joint_mrad[1] = to_mrad(ARM_EYE_Q2);
        out->joint_mrad[2] = to_mrad(ARM_EYE_Q3);
    } else {
        out->joint_mrad[0] = to_mrad(ARM_HOME_Q1);
        out->joint_mrad[1] = to_mrad(ARM_HOME_Q2);
        out->joint_mrad[2] = to_mrad(ARM_HOME_Q3);
    }
}

static int32_t round_um(double um)
{
    if (um >= (double)INT32_MAX) {
        return INT32_MAX;
    }
    if (um <= (double)INT32_MIN) {
        return INT32_MIN;
    }
    return (int32_t)(um < 0.0 ? um - 0.5 : um + 0.5);
}

void source_ctl_stamp_eye(const struct eye_model *eye, int64_t issued_ns,
                          struct signal_arm *arm)
{
    double x;
    double y;

    if (eye == NULL || arm == NULL || (arm->flags & SIGNAL_ARM_EYE) == 0) {
        return;
    }
    if (!eye_model_visible(eye, issued_ns)) {
        /* The lid is down: the tracker sends that it cannot see the eye. */
        arm->flags |= SIGNAL_ARM_EYE_HIDDEN;
        arm->eye_um[0] = 0;
        arm->eye_um[1] = 0;
        return;
    }
    eye_model_at(eye, issued_ns, &x, &y);
    arm->eye_um[0] = round_um(x);
    arm->eye_um[1] = round_um(y);
}

_Static_assert(SOURCE_URGENT_PERIOD_NS % SOURCE_TICK_NS == 0,
               "the URGENT period must be a whole number of ticks");

void source_schedule_start(int64_t next_ns[3], int64_t tick_origin_ns)
{
    if (next_ns == NULL) {
        return;
    }
    next_ns[SIGNAL_CLASS_URGENT - 1] = add_period(tick_origin_ns, SOURCE_URGENT_PERIOD_NS);
    next_ns[SIGNAL_CLASS_COMMAND - 1] = 0;
    next_ns[SIGNAL_CLASS_BACKGROUND - 1] = 0;
}

void source_schedule_restart(uint32_t class_id, int64_t now_ns,
                             int64_t next_ns[3])
{
    int64_t period = period_of(class_id);

    if (next_ns == NULL || period <= 0) {
        return;
    }
    next_ns[class_id - 1] = add_period(now_ns, period);
}

/*
 * The next time after a class was taken at now_ns: the previous time
 * plus whole periods, the first one after now, so the schedule does
 * not drift.
 */
static int64_t next_due(int64_t prev_ns, int64_t now_ns, int64_t period)
{
    int64_t next;

    if (prev_ns <= 0 || period <= 0) {
        return add_period(now_ns, period);
    }
    next = add_period(prev_ns, period);
    if (next <= now_ns) {
        int64_t behind = now_ns - prev_ns;

        next = add_period(prev_ns, (behind / period + 1) * period);
    }
    return next;
}

uint32_t source_schedule_take(const struct source_control *ctl, int64_t now_ns,
                              int64_t next_ns[3])
{
    static const uint32_t order[3] = {
        SIGNAL_CLASS_URGENT,
        SIGNAL_CLASS_COMMAND,
        SIGNAL_CLASS_BACKGROUND
    };
    int i;

    if (ctl == NULL || next_ns == NULL) {
        return 0;
    }
    for (i = 0; i < 3; i++) {
        uint32_t class_id = order[i];
        int index = (int)class_id - 1;

        if (class_id == SIGNAL_CLASS_URGENT && !ctl->urgent_on) {
            continue;
        }
        if (now_ns + SOURCE_TICK_NS / 2 < next_ns[index]) {
            continue;
        }
        next_ns[index] = next_due(next_ns[index], now_ns, period_of(class_id));
        return class_id;
    }
    return 0;
}

unsigned source_flood_due(int flood, int64_t now_ns, int64_t *next_ns)
{
    if (!flood || next_ns == NULL) {
        return 0;
    }
    if (now_ns < *next_ns) {
        return 0;
    }
    *next_ns = add_period(now_ns, SOURCE_FLOOD_PERIOD_NS);
    return SOURCE_FLOOD_BATCH;
}

unsigned source_flood_room(unsigned long recorded, unsigned long cap,
                           unsigned want)
{
    unsigned long limit;
    unsigned long room;

    if (cap <= SOURCE_FLOOD_RESERVE) {
        return 0;
    }
    limit = cap - SOURCE_FLOOD_RESERVE;
    if (recorded >= limit) {
        return 0;
    }
    room = limit - recorded;
    return room < want ? (unsigned)room : want;
}

static const char *mode_name(int flood, int urgent_on)
{
    if (flood && !urgent_on) {
        return "flood+mute";
    }
    if (flood) {
        return "flood";
    }
    if (!urgent_on) {
        return "mute";
    }
    return "normal";
}

enum source_mode_restore source_ctl_restore_mode(struct source_control *ctl,
                                                 int known, int flood,
                                                 int urgent_on,
                                                 unsigned long waiting,
                                                 unsigned long cap,
                                                 char *line, size_t line_cap)
{
    char scratch[8];

    if (line == NULL || line_cap == 0) {
        line = scratch;
        line_cap = sizeof scratch;
    }
    if (ctl == NULL || !known) {
        if (ctl != NULL) {
            ctl->flood = 0;
            ctl->urgent_on = 1;
        }
        snprintf(line, line_cap,
                 "source: the book of the dead source holds no mode; "
                 "mode is normal");
        return SOURCE_RESTORE_UNKNOWN;
    }
    ctl->urgent_on = urgent_on ? 1 : 0;
    if (flood && source_flood_room(waiting, cap, 1) == 0) {
        ctl->flood = 0;
        snprintf(line, line_cap,
                 "source: mode of the dead source was %s; flood stays off: "
                 "%lu of %lu issued numbers wait to be closed and %u are kept "
                 "for the live schedule; mode is %s",
                 mode_name(1, ctl->urgent_on), waiting, cap,
                 (unsigned)SOURCE_FLOOD_RESERVE, mode_name(0, ctl->urgent_on));
        return SOURCE_RESTORE_NO_FLOOD;
    }
    ctl->flood = flood ? 1 : 0;
    snprintf(line, line_cap, "source: restored the mode of the dead source: %s",
             mode_name(ctl->flood, ctl->urgent_on));
    return SOURCE_RESTORE_ALL;
}

int source_send_stuck(int64_t since_ns, int64_t now_ns, int64_t limit_ns)
{
    if (since_ns <= 0 || limit_ns < 0 || now_ns < since_ns) {
        return 0;
    }
    return now_ns - since_ns > limit_ns;
}
