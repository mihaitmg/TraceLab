/* The closing line still links a block: no later stop shows it. */
#include <stdlib.h>

struct Node {
    int value;
    struct Node *next;
};

static struct Node *list;
static char *spare;

int main(void) {
    struct Node *last = calloc(1, sizeof *last);
    list = last;
    spare = malloc(8);
    last->value = 1;
    last->next = calloc(1, sizeof *last); }
