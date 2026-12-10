#include <stdlib.h>

static char *early;

/* Priority 100 runs before the journal shim attaches (priority 101). */
__attribute__((constructor(100))) static void prepare(void) {
    early = malloc(48);
}

int main(void) {
    if (early == NULL) {
        return 1;
    }
    free(early);
    return 0;
}
