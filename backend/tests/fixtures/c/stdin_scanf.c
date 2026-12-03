#include <stdio.h>

int main(void) {
    int count = 0, total = 0, value;
    while (scanf("%d", &value) == 1) {
        total += value;
        count++;
    }
    printf("count=%d total=%d", count, total);
    return 0;
}
