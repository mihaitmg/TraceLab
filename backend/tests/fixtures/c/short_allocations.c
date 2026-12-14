#include <stdlib.h>

struct Msg {
    int tag;
    char body[60];
};

struct Tail {
    int n;
    int data[];
};

struct GnuTail {
    int n;
    int data[0];
};

int main(void) {
    int *three = malloc(3);
    three[0] = 1;
    int *none = malloc(0);
    none[0] = 2;
    struct Msg *head = malloc(8);
    head[0].tag = 3;
    struct Tail *tail = malloc(sizeof *tail + 2 * sizeof(int));
    tail->data[1] = 4;
    struct GnuTail *gnu = malloc(sizeof *gnu + 2 * sizeof(int));
    gnu->data[1] = 5;
    free(three);
    free(none);
    free(head);
    free(tail);
    free(gnu);
    return 0;
}
