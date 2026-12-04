/* Union-find with heap nodes reached through a pointer table (UFNode **). */
#include <stdio.h>
#include <stdlib.h>

typedef struct UFNode {
    int id;
    int rank;
    struct UFNode *parent;
} UFNode;

UFNode *find_root(UFNode *n) {
    while (n->parent != n)
        n = n->parent;
    return n;
}

void join(UFNode *a, UFNode *b) {
    UFNode *ra = find_root(a);
    UFNode *rb = find_root(b);
    if (ra == rb)
        return;
    if (ra->rank < rb->rank) {
        ra->parent = rb;
    } else {
        rb->parent = ra;
        if (ra->rank == rb->rank)
            ra->rank++;
    }
}

int main(void) {
    int count = 6;
    UFNode **nodes = malloc(count * sizeof(UFNode *));
    for (int i = 0; i < count; i++) {
        nodes[i] = malloc(sizeof(UFNode));
        nodes[i]->id = i;
        nodes[i]->rank = 0;
        nodes[i]->parent = nodes[i];
    }
    join(nodes[0], nodes[1]);
    join(nodes[2], nodes[3]);
    join(nodes[1], nodes[3]);
    join(nodes[4], nodes[5]);
    printf("root(3)=%d\n", find_root(nodes[3])->id);
    for (int i = 0; i < count; i++)
        free(nodes[i]);
    free(nodes);
    return 0;
}
