#include <stdlib.h>

int main(void) {
    char *bufs[3];
    for (int i = 0; i < 3; i++) bufs[i] = malloc(8 + i);
    for (int i = 0; i < 3; i++) free(bufs[i]);
    return 0;
}
