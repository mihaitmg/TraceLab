/* A one-line loop hands each block to putenv: no stop sees the index values. */
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static void set_all(void) {
    char *a[2];
    a[0] = strdup("A=1");
    a[1] = strdup("B=2");
    for (int i = 0; i < 2; i++) putenv(a[i]);
}

int main(void) {
    set_all();
    printf("%s %s\n", getenv("A"), getenv("B"));
    return 0;
}
