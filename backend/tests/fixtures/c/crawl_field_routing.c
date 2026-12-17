/* Pointer members whose target is no struct (void *, enum E *, struct Node ***) next to
   one whose target is a union, which the crawl must keep following. */
#include <stdio.h>
#include <stdlib.h>

enum Mode { OFF, ON };

struct Node {
    int key;
    struct Node *next;
};

union Cell {
    long raw;
    struct Node *node;
};

struct Holder {
    int n;
    void *payload;
    enum Mode *mode;
    union Cell *cell;
    struct Node ***far;
};

int main(void) {
    struct Holder *h = malloc(sizeof *h);
    h->n = 2;
    h->payload = malloc(4 * sizeof(int));
    h->mode = malloc(3 * sizeof(enum Mode));
    h->cell = malloc(sizeof *h->cell);
    h->cell->node = malloc(sizeof(struct Node));
    h->cell->node->key = 42;
    h->cell->node->next = NULL;
    struct Node **table = malloc(2 * sizeof(struct Node *));
    table[0] = h->cell->node;
    table[1] = NULL;
    h->far = malloc(2 * sizeof(struct Node **));
    h->far[0] = table;
    h->far[1] = NULL;
    int *view = h->payload;
    for (int i = 0; i < 4; i++)
        view[i] = i * i;
    printf("view=%d key=%d\n", view[3], h->far[0][0]->key);
    free(h->far);
    free(table);
    free(h->cell->node);
    free(h->cell);
    free(h->mode);
    free(h->payload);
    free(h);
    return 0;
}
