/* The step of a for loop runs after its body, never on entry. */
#include <stdlib.h>

struct Cell {
    int val;
    struct Cell *next;
};

static struct Cell *chain(int n) {
    struct Cell *head = NULL;
    while (n-- > 0) {
        struct Cell *cell = malloc(sizeof *cell);
        cell->val = n;
        cell->next = head;
        head = cell;
    }
    return head;
}

int main(void) {
    struct Cell *kept = chain(3);
    struct Cell *p = chain(1);
    int sum = 0;
    free(p);
    for (p = kept; p != NULL; p = p->next)
        sum += p->val;
    struct Cell *lost = chain(1);
    for (p = lost; sum < 4; p = p->next) {
        free(p);
        sum++;
    }
    while (kept != NULL) {
        struct Cell *next = kept->next;
        free(kept);
        kept = next;
    }
    return sum - 4;
}
