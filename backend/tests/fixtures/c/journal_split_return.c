/* A return statement split over lines: GDB stops on the continuation line. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct node { int key; char name[32]; };

static struct node *make_a(void) {
    return
        calloc(1, sizeof(struct node));
}

static char *make_b(const char *prefix, const char *s) {
    size_t n = strlen(prefix) + strlen(s) + 1;
    return strcat(strcpy(malloc(n),
                         prefix), s);
}

int main(void) {
    struct node *a = make_a();
    char *b = make_b("x", "y");
    printf("%d %s\n", a->key, b);
    free(a);
    free(b);
    return 0;
}
