/* Ignores SIGTERM: Valgrind follows the disposition, so Callgrind never dumps and the
 * run ends with SIGKILL after the grace period. */
#include <signal.h>

volatile unsigned long counter;

int main(void) {
    signal(SIGTERM, SIG_IGN);
    for (;;)
        counter++;
}
