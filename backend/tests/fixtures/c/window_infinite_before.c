/* The window start is after a loop that never ends. */
#include <stdio.h>

int main(void) {
    volatile unsigned long spins = 0;
    while (spins != (unsigned long)-1 || spins == 0) {
        spins++;
    }
    printf("unreachable %lu\n", spins);
    return 0;
}
