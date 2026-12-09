#include <stdlib.h>
#include <string.h>

struct Node {
    int value;
    struct Node *next;
};

static struct Node *cache_head(struct Node *node) {
    static struct Node *cached; /* function-scope static: lives in .bss */
    if (node)
        cached = node;
    return cached;
}

static struct Node *make_node(int value) {
    struct Node *node = malloc(sizeof(struct Node));
    node->value = value;
    node->next = NULL;
    return node;
}

static void drop_local(void) {
    struct Node *temp = make_node(7);
    temp->value = 8;
}

static void free_list(struct Node *head) {
    while (head) {
        struct Node *next = head->next;
        free(head);
        head = next;
    }
}

int main(void) {
    struct Node *list = make_node(1);
    list->next = make_node(2);
    cache_head(make_node(3));
    make_node(4);
    drop_local();

    char *text = malloc(16);
    strcpy(text, "walk");
    text += 2;
    text -= 2;

    int *grow = malloc(2 * sizeof(int));
    grow = realloc(grow, 64 * sizeof(int));

    struct Node *spare = make_node(5);
    spare = make_node(6);

    free_list(list);
    list = NULL;

    free(spare);
    free(grow);
    free(text);
    return 0;
}
