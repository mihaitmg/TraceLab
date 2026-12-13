/* getline fails before it allocates: with a NULL line, n is never set by anyone. */
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    char *line = NULL;
    size_t n;
    FILE *out = fopen("/dev/null", "w");
    fgetc(out); /* a write-only stream: sets its error flag */
    printf("%d\n", (int)getline(&line, &n, out));
    free(line);
    fclose(out);
    return 0;
}
