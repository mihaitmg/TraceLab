/* argz_add reallocates the vector inside libc, out of the journal's sight. */
#define _GNU_SOURCE
#include <argz.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    size_t len = 2;
    char *argz = malloc(len);
    char *fence = malloc(32);
    memcpy(argz, "a", 2);
    argz_add(&argz, &len, "a-much-longer-entry-that-forces-a-realloc-of-the-vector");
    printf("%zu\n", argz_count(argz, len));
    free(argz);
    free(fence);
    return 0;
}
