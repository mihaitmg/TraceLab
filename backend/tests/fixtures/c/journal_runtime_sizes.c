/* Blocks M14 could not size: a runtime size, a returned block, an argument. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct Node {
    int value;
    struct Node *next;
};

static struct Node *make(int value) {
    (void)value;
    return malloc(sizeof(struct Node));
}

static void consume(void *p) {
    free(p);
}

int main(void) {
    const char *s = "runtime";
    char *c = malloc(strlen(s) + 1);
    strcpy(c, s);
    struct Node *n = make(4);
    n->value = 4;
    n->next = NULL;
    consume(malloc(8));
    printf("%s %d\n", c, n->value);
    c = NULL;
    free(n);
    return 0;
}
