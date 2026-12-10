#include <stdlib.h>

struct Node {
    int value;
    struct Node *next;
};

/* Tables returned by a helper stay untracked: their size is not captured. */
static struct Node **global_small;
static struct Node **global_large;

static struct Node **make_table(size_t slots) {
    return calloc(slots, sizeof(struct Node *));
}

int main(void) {
    struct Node **small = make_table(4);     /* brk heap */
    struct Node **large = make_table(20000); /* >= 128 KiB: mmap'd */
    global_small = make_table(4);
    global_large = make_table(20000);

    struct Node *a = malloc(sizeof(struct Node));
    a->value = 1;
    a->next = NULL;
    small[1] = a;
    a = NULL;

    struct Node *b = malloc(sizeof(struct Node));
    b->value = 2;
    b->next = NULL;
    large[19999] = b;
    b = NULL;

    struct Node *c = malloc(sizeof(struct Node));
    c->value = 3;
    c->next = NULL;
    global_small[2] = c;
    c = NULL;

    struct Node *d = malloc(sizeof(struct Node));
    d->value = 4;
    d->next = NULL;
    global_large[12345] = d;
    d = NULL;

    free(global_large[12345]);
    free(global_small[2]);
    free(large[19999]);
    free(small[1]);
    free(global_large);
    free(global_small);
    free(large);
    free(small);
    return 0;
}
