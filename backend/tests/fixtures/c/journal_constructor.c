#include <stdio.h>
#include <stdlib.h>

static char *early;

__attribute__((constructor)) static void prepare(void) {
    early = malloc(48);
}

int main(void) {
    if (early == NULL) {
        return 1;
    }
    early[0] = 'x';
    printf("%c\n", early[0]);
    free(early);
    return 0;
}
