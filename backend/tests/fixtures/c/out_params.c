#include <stdio.h>

void swap(int *a, int *b) {
    int t = *a;
    *a = *b;
    *b = t;
}

int main(void) {
    int x = 1;
    int y = 2;
    int steps = 0;
    swap(&x, &y);
    steps++;
    printf("x=%d y=%d steps=%d\n", x, y, steps);
    return 0;
}
