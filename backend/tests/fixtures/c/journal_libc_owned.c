/* Blocks libc allocates on the program's behalf; each size is printed by the program. */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char *a = strdup("journal");
    printf("strdup %zu\n", strlen(a) + 1);
    char *b = strndup("journal-tracking", 7);
    printf("strndup %zu\n", strlen(b) + 1);
    char *line = NULL;
    size_t cap = 0;
    getline(&line, &cap, stdin);
    printf("getline %zu\n", cap);
    getline(&line, &cap, stdin);
    printf("getline %zu\n", cap);
    char *msg = NULL;
    int len = asprintf(&msg, "%s-%d", a, 42);
    printf("asprintf %d\n", len + 1);
    int *arr = reallocarray(NULL, 6, sizeof *arr);
    printf("reallocarray %zu\n", 6 * sizeof *arr);
    free(arr);
    free(msg);
    free(line);
    free(b);
    free(a);
    return 0;
}
