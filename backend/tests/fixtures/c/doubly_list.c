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
    DNode *first = push_back(NULL, 3);
    DNode *last = first;
    last = push_back(last, 6);
    last = push_back(last, 9);
    int sum = 0;
    for (DNode *cur = last; cur != NULL; cur = cur->prev)
        sum += cur->data;
    printf("sum=%d\n", sum);
    return 0;
}
