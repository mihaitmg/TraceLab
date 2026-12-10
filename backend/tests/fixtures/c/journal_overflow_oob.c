/* With a tiny journal the loop overflows it: a reused address must not keep its old size. */
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    char *a = malloc(16);
    for (int i = 0; i < 100; i++) free(malloc(1000));
    free(a);
    char *b = malloc(24);
    b[20] = 'x';
    printf("%c %p\n", b[20], (void *)b);
    free(b);
    return 0;
}
