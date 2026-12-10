/* helper() leaks a block; stepped over in "over" mode, the leak lands on its call line. */
#include <stdlib.h>

static void helper(void) {
    int *lost = malloc(sizeof *lost);
    *lost = 7;
}

static void tidy(void) {
    int *kept = malloc(sizeof *kept);
    *kept = 1;
    free(kept);
}

int main(void) {
    tidy();
    helper();
    tidy();
    return 0;
}
