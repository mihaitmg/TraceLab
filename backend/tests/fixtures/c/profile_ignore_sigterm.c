/* Ignores SIGTERM: Valgrind follows the disposition, so Callgrind never dumps and the
 * run ends with SIGKILL after the grace period. The loop's back edge is conditional for
 * the reason given in profile_spin.c. */
#include <signal.h>

volatile unsigned long counter = 1;

int main(void) {
    signal(SIGTERM, SIG_IGN);
    while (counter != 0)
        counter++;
    return 0;
}
