#include <stdlib.h>

int main(void) {
    for (int i = 0; i < 20; i++) {
        char *p = malloc(16);
        p[0] = 1;
        free(p);
    }
    return 0;
}
