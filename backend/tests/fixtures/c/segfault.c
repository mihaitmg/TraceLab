#include <stddef.h>

struct Cell {
    int value;
    struct Cell *next;
};

int main(void) {
    struct Cell *head = NULL;
    int x = 1;
    head->value = x;
    return 0;
}
