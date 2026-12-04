#include <stdio.h>
#include <stdlib.h>

struct Link {
    int tag;
    struct Link *next;
};

static struct Link *anchor;
static char *interior;

static struct Link *make_link(int tag, struct Link *next) {
    struct Link *link = malloc(sizeof(struct Link));
    link->tag = tag;
    link->next = next;
    return link;
}

int main(void) {
    /* still reachable: a global keeps the start of the block */
    anchor = make_link(1, NULL);

    /* possibly lost: only an interior pointer survives */
    char *buffer = malloc(64);
    interior = buffer + 8;
    buffer = NULL;

    /* definitely lost (outer) + indirectly lost (inner, reachable only from outer) */
    struct Link *chain = make_link(2, make_link(3, NULL));
    chain = NULL;

    /* invalid write one element past the end of a heap array */
    int *values = malloc(4 * sizeof(int));
    for (int i = 0; i <= 4; i++)
        values[i] = i;
    free(values);

    printf("done %d\n", anchor->tag);
    return 0;
}
