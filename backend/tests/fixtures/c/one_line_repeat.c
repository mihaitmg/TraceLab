#include <stdlib.h>

struct Node {
    int value;
};

static struct Node *make_node(int value) {
    struct Node *node = malloc(sizeof(struct Node));
    node->value = value;
    return node;
}

static void touch(struct Node *node) {
    node->value++;
}

static struct Node *grab(void) { struct Node *n = make_node(1); touch(n); return n; }

int main(void) {
    struct Node *kept = grab();
    free(kept);
    return 0;
}
