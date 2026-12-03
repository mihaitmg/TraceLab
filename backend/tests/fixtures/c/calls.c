#include <stdio.h>
#include <stdlib.h>

int square(int v) {
    int r = v * v;
    return r;
}

int fact(int n) {
    if (n <= 1)
        return 1;
    return n * fact(n - 1);
}

int main(void) {
    int *box = malloc(sizeof(int));
    *box = 4;
    printf("square=%d\n", square(*box));
    int f = fact(3);
    printf("fact=%d\n", f);
    free(box);
    return 0;
}
