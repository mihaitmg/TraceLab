/* Helpers that only pass scalars to libc keep over mode's leak checks on. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double norm(double x, double y) {
    return sqrt(x * x + y * y);
}

static void seed(void) {
    srand(time(NULL));
}

int main(void) {
    seed();
    double d = norm(3, 4);
    int *leak = malloc(sizeof *leak);
    *leak = (int)d;
    leak = NULL;
    printf("%f\n", d);
    return 0;
}
