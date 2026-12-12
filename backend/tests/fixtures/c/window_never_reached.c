/* The window starts in a function the program never calls. */
#include <stdio.h>

static int never_called(int x) {
    int doubled = x * 2;
    return doubled;
}

int main(void) {
    int total = 0;
    for (int i = 0; i < 3; i++) {
        total += i;
    }
    printf("%d\n", total);
    return total > 100 ? never_called(total) : 0;
}
