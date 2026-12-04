/* Doubly linked list: every node links forward (next) and backward (prev). */
#include <stdio.h>
#include <stdlib.h>

typedef struct DNode {
    int data;
    struct DNode *prev;
    struct DNode *next;
} DNode;

DNode *push_back(DNode *tail, int data) {
    DNode *n = malloc(sizeof(DNode));
    n->data = data;
    n->prev = tail;
    n->next = NULL;
    if (tail != NULL)
        tail->next = n;
    return n;
}

int main(void) {
    DNode *head = push_back(NULL, 3);
    DNode *tail = head;
    tail = push_back(tail, 6);
    tail = push_back(tail, 9);
    tail = push_back(tail, 12);
    int sum = 0;
    for (DNode *cur = tail; cur != NULL; cur = cur->prev)
        sum += cur->data;
    printf("sum=%d\n", sum);
    return 0;
}
