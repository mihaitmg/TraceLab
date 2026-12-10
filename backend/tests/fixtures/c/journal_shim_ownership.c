#define _GNU_SOURCE
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char *s = strdup("abc");
    char *t = strndup("hello", 2);
    char *line = NULL;
    size_t n = 0;
    while (getline(&line, &n, stdin) != -1) {
        printf("n=%zu\n", n);
    }
    char *a = NULL;
    if (asprintf(&a, "%d", 12345) < 0) {
        return 1;
    }
    int *p = malloc(4);
    int *r = reallocarray(p, 10, 4);
    char *where = realpath("/", NULL);
    if (s == NULL || t == NULL || r == NULL || where == NULL) {
        return 1;
    }
    printf("realpath=%zu\n", strlen(where) + 1);
    free(where);
    free(r);
    free(a);
    free(line);
    free(t);
    free(s);
    return 0;
}
