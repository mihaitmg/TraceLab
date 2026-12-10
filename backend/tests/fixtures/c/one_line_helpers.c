#include <stdlib.h>

struct Node {
    int value;
    struct Node *next;
};

static struct Node *make_node(int value) {
    struct Node *node = malloc(sizeof(struct Node));
    node->value = value;
    node->next = NULL;
    return node;
}

static struct Node *wrap(int value) { return make_node(value); }

static struct Node *rewrap(int value) {
    return wrap(value);
}

static void release(struct Node *node) {
    free(node);
}

int main(void) {
    struct Node *kept = rewrap(1);
    release(wrap(2));
    free(kept);
    return 0;
}
