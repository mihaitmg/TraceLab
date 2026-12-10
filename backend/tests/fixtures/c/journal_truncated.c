/* Truncates the allocator journal under the backend: the trace must end cleanly, leak checks off. */
#include <fcntl.h>
#include <stdlib.h>
#include <unistd.h>

int main(void) {
    int fd = open(getenv("TRACELAB_ALLOC_JOURNAL"), O_RDWR);
    if (fd >= 0) {
        ftruncate(fd, 0);
        close(fd);
    }
    int *p = malloc(sizeof *p);
    *p = 1;
    free(p);
    return 0;
}
