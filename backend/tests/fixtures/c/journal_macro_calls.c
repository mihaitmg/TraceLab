/* A function-like macro is no library call: nothing it is handed is pinned. */
#include <stdio.h>
#include <stdlib.h>
#define MAX(a, b) ((a) > (b) ? (a) : (b))

struct node { int h; struct node *l, *r; };

static int height(struct node *n) { return n ? n->h : 0; }

int main(void) {
    struct node *root = calloc(1, sizeof *root);
    root->l = calloc(1, sizeof *root);
    root->h = 1 + MAX(height(root->l), height(root->r));
    root->l = NULL;
    printf("%d\n", root->h);
    free(root);
    return 0;
}
