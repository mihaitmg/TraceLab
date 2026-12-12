/* A list built in a loop: a recording window opens at the 5th insert. */
#include <stdio.h>
#include <stdlib.h>

struct Node {
    int value;
    struct Node *next;
};

static struct Node *insert(struct Node *head, int value) {
    struct Node *node = malloc(sizeof *node);
    node->value = value;
    node->next = head;
    return node;
}

int main(void) {
    struct Node *head = NULL;
    for (int i = 0; i < 8; i++) {
        head = insert(head, i * 10);
    }
    int sum = 0;
    for (struct Node *p = head; p != NULL; p = p->next) {
        sum += p->value;
    }
    printf("sum %d\n", sum);
    head->next->next = NULL; /* drops the rest of the list */
    while (head != NULL) {
        struct Node *next = head->next;
        free(head);
        head = next;
    }
    printf("done\n");
    return 0;
}
