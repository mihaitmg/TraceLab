/* Reads uninitialised stack memory: the shim must leave the same bytes there every run. */
#include <stdio.h>

static unsigned peek(void) {
    unsigned junk[64];
    unsigned mix = 0;
    for (int i = 0; i < 64; i++)
        mix = mix * 31 + junk[i];
    return mix;
}

int main(void) {
    printf("%u\n", peek());
    return 0;
}
