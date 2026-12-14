/* Typedefs whose ptype shows a struct body that is not the type itself: an array of
   structs, an array of pointers, function pointers and a triple pointer. */
#include <stdlib.h>

struct Node {
    int key;
    struct Node *next;
};
typedef struct Node NodePair[2];
typedef struct Node *NodeTable[2];
typedef struct Node *(*NodeMaker)(int);
typedef struct Node (*NodeByValue)(int);
typedef struct Node ***NodeRef3;

struct Kit {
    int id;
    NodeTable slots;
    NodeMaker make;
    NodeRef3 far;
};

static struct Node *make_node(int key) {
    struct Node *node = malloc(sizeof *node);
    node->key = key;
    node->next = NULL;
    return node;
}

static struct Node by_value(int key) {
    return (struct Node){key, NULL};
}

static int callbacks(void) {
    NodeMaker make = make_node;
    struct Node *(*spelled)(int) = make_node;
    NodeByValue value = by_value;
    struct Node *made = make(3);
    struct Node **link = &made;
    struct Kit *kit = calloc(1, sizeof *kit);
    kit->id = 5;
    kit->make = make;
    kit->far = &link;
    kit->slots[1] = made;
    int total = made->key + value(4).key;
    total += spelled == make ? 0 : 1;
    free(made);
    free(kit);
    return total;
}

static int array(void) {
    NodePair pair = {{1, NULL}, {2, NULL}};
    pair[0].next = make_node(10);
    pair[1].next = make_node(20);
    int total = pair[0].next->key + pair[1].next->key;
    free(pair[0].next);
    free(pair[1].next);
    return total;
}

int main(void) {
    int total = callbacks();
    total += array();
    return total == 37 ? 0 : 1;
}
