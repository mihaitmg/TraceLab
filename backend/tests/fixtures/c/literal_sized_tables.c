/* Pointer tables sized by literals or a macro: no frame scalar holds any length, so
   only the allocator's byte sizes can say how many slots, rows and columns there are. */
#include <stdio.h>
#include <stdlib.h>

#define SIZE 4

struct Node {
    int key;
    struct Node *next;
};

struct Item {
    int id;
    int qty;
};

int main(void) {
    int **grid = malloc(3 * sizeof(int *));
    for (int r = 0; r < 3; r++) {
        grid[r] = malloc(4 * sizeof(int));
        for (int c = 0; c < 4; c++)
            grid[r][c] = r * 10 + c;
    }
    struct Node **table = calloc(SIZE, sizeof(struct Node *));
    for (int k = 1; k <= 6; k++) {
        struct Node *node = malloc(sizeof *node);
        node->key = k;
        node->next = table[k % SIZE];
        table[k % SIZE] = node;
    }
    struct Item **items = malloc(2 * sizeof(struct Item *));
    for (int k = 0; k < 2; k++) {
        items[k] = malloc(sizeof *items[k]);
        items[k]->id = k + 1;
        items[k]->qty = (k + 1) * 5;
    }
    printf("grid=%d items=%d\n", grid[2][3], items[1]->qty);
    for (int k = 0; k < 2; k++)
        free(items[k]);
    free(items);
    for (int b = 0; b < SIZE; b++) {
        while (table[b]) {
            struct Node *dead = table[b];
            table[b] = dead->next;
            free(dead);
        }
    }
    free(table);
    for (int r = 0; r < 3; r++)
        free(grid[r]);
    free(grid);
    return 0;
}
