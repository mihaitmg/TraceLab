/* A loop on one line allocates three blocks in a single step. */
#include <stdlib.h>

int main(void) {
    int i;
    int *rows[3];
    for (i = 0; i < 3; i++) rows[i] = malloc(16);
    for (i = 0; i < 3; i++) {
        free(rows[i]);
        rows[i] = NULL;
    }
    return 0;
}
