/*
 * The priorities of the three classes and of the node itself (D-033).
 */
#include "signal_sched.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int failures;

static void expect_int(const char *name, int got, int want)
{
    if (got == want) {
        printf("PASS %s\n", name);
        return;
    }
    printf("FAIL %s (got %d, want %d)\n", name, got, want);
    failures++;
}

int main(void)
{
    expect_int("build name", strcmp(SIGNAL_BUILD_NAME, "ours"), 0);
    expect_int("own priority", SIGNAL_PRIO_OWN, 10);
    expect_int("URGENT", signal_class_priority(SIGNAL_CLASS_URGENT), 30);
    expect_int("COMMAND", signal_class_priority(SIGNAL_CLASS_COMMAND), 20);
    expect_int("BACKGROUND", signal_class_priority(SIGNAL_CLASS_BACKGROUND), 12);
    expect_int("unknown class", signal_class_priority(0), -1);
    if (failures != 0) {
        printf("%d test(s) failed\n", failures);
        return EXIT_FAILURE;
    }
    printf("all tests passed\n");
    return EXIT_SUCCESS;
}
