/* Replaces the journal's path with a FIFO before main: the backend must not open it. */
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

__attribute__((constructor(200))) static void swap_journal(void) {
    const char *path = getenv("TRACELAB_ALLOC_JOURNAL");
    if (path != NULL && unlink(path) == 0)
        mkfifo(path, 0600);
}

int main(void) {
    int *p = malloc(sizeof *p);
    *p = 1;
    free(p);
    return 0;
}
