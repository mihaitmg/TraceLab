/* The test interrupts one malloc per round with SIGUSR1, one instruction later each time. */
#include <signal.h>
#include <stdlib.h>

#define ROUNDS 1000

static volatile sig_atomic_t handled;

static void on_signal(int number) {
    (void)number;
    free(malloc(8)); /* not async-signal-safe, but programs do it */
    handled++;
}

static void next_round(int round) {
    (void)round;
}

int main(void) {
    signal(SIGUSR1, on_signal);
    for (int round = 0; round < ROUNDS; round++) {
        next_round(round);
        free(malloc(16));
    }
    return handled > 0 ? 0 : 1;
}
