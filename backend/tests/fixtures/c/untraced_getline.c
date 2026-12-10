/* getline grows the buffer it is handed through &line. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    char *line = malloc(4);
    size_t cap = 4;
    char text[] = "hello world, this line is longer than four bytes\n";
    FILE *f = fmemopen(text, sizeof text - 1, "r");
    getline(&line, &cap, f);
    fclose(f);
    f = NULL;
    printf("%s", line);
    free(line);
    return 0;
}
