#ifndef SIGNAL_SCHED_H
#define SIGNAL_SCHED_H

/*
 * Numeric priorities for the three classes. No QNX headers: the
 * processes pass these numbers to pthread_setschedparam. The usual
 * unprivileged ceiling is 63 (QNX 8.0 docs, pthread_setschedparam), so
 * all of them stay below it, above the node's own priority of 10.
 */

#include "signal_msg.h"

#define SIGNAL_PRIO_OWN 10
#define SIGNAL_PRIO_BACKGROUND 12
#define SIGNAL_PRIO_COMMAND 20
#define SIGNAL_PRIO_URGENT 30
#define SIGNAL_BUILD_NAME "ours"

/* Negative when class_id is not one of the three classes. */
static inline int signal_class_priority(uint32_t class_id)
{
    switch (class_id) {
    case SIGNAL_CLASS_URGENT:
        return SIGNAL_PRIO_URGENT;
    case SIGNAL_CLASS_COMMAND:
        return SIGNAL_PRIO_COMMAND;
    case SIGNAL_CLASS_BACKGROUND:
        return SIGNAL_PRIO_BACKGROUND;
    default:
        return -1;
    }
}

#endif
