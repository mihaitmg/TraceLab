/* Blocks handed to libc calls that keep them: the program's own pointers are dropped. */
#define _GNU_SOURCE
#include <search.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int compare(const void *a, const void *b) { return strcmp(a, b); }

static void export_setting(const char *setting) {
    char *copy = strdup(setting);
    putenv(copy);
}

int main(void) {
    char *s = strdup("TRACELAB_A=1");
    putenv(s);
    s = NULL;

    char *buf = malloc(BUFSIZ);
    setvbuf(stdout, buf, _IOFBF, BUFSIZ);
    buf = NULL;

    void *root = NULL;
    const char *keys[] = {"b", "a", "c"};
    for (int i = 0; i < 3; i++) {
        tsearch(strdup(keys[i]), &root, compare);
    }

    export_setting("TRACELAB_B=2");
    char *scratch = malloc(8);
    free(scratch);
    printf("%s %s\n", getenv("TRACELAB_A"), getenv("TRACELAB_B"));
    return 0;
}
