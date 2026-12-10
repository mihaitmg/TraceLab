/* A loop on one line frees three blocks in a single step: the trace sees only the first. */
#include <stdlib.h>

int main(void) {
    int *bufs[3];
    for (int i = 0; i < 3; i++) {
        bufs[i] = malloc(sizeof(int) * 4);
    }
    for (int i = 0; i < 3; i++) free(bufs[i]);
    for (int i = 0; i < 3; i++) {
        bufs[i] = NULL;
    }
    return 0;
}
