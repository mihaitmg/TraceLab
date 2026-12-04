/* Circular singly linked list: the tail links back to the head to close the ring. */
#include <stdio.h>
#include <stdlib.h>

struct Ring {
    int value;
    struct Ring *link;
};

int main(void) {
    struct Ring *head = NULL;
    struct Ring *tail = NULL;
    for (int k = 1; k <= 5; k++) {
        struct Ring *cell = malloc(sizeof(struct Ring));
        cell->value = k * 11;
        cell->link = NULL;
        if (head == NULL)
            head = cell;
        else
            tail->link = cell;
        tail = cell;
    }
    tail->link = head;
    struct Ring *walk = head;
    int total = 0;
    do {
        total += walk->value;
        walk = walk->link;
    } while (walk != head);
    printf("total=%d\n", total);
    return 0;
}
