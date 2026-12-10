/* One-line loops: the index is assigned by the line itself. */
#include <stdio.h>

static int noise(void) {
    volatile int junk[8];
    for (int k = 0; k < 8; k++) junk[k] = 1000 + k;
    return junk[3];
}

static int sum(void) {
    int a[2] = {1, 2};
    int s = 0;
    for (int i = 0; i < 2; i++) s += a[i];
    return s;
}

int main(void) {
    noise();
    printf("%d\n", sum());
    return 0;
}
