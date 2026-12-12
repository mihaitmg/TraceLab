/* Never terminates: the profile must be cut by the wall-clock timeout. The loop tests a
 * condition on every pass, so its back edge is a conditional branch on every
 * architecture: Callgrind on arm64 counts each plain branch as a call, and an endless
 * unconditional loop fills its call stack instead of running into the timeout. */
volatile unsigned long counter = 1;

static void spin(void) {
    while (counter != 0)
        counter++;
}

int main(void) {
    spin();
    return 0;
}
