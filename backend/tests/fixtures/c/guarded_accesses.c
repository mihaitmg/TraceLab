/* Accesses that run only when a guard on their own statement lets them: each shape comes
   with a twin whose guard is wrong, so the access does run. */
#include <stdio.h>
#include <stdlib.h>

struct Cell {
    int val;
    struct Cell *next;
};

int main(void) {
    int a[4] = {4, 3, 2, 1};
    int i = 4, j = -1, key = 0, alive = 0, hits = 0;
    while (j >= 0 && a[j] > key) {
        j--;
    }
    if (i < 4) a[i] = 0;
    int x = (i < 4) ? a[i] : -1;
    if (i >= 4) hits = 1; else a[i] = 2;
    int ok = i < 4
        && a[i] > 0;
    switch (i) { case 3: a[i] = 1; break; default: hits++; }
    struct Cell *cell = malloc(sizeof *cell);
    cell->val = 1;
    cell->next = NULL;
    free(cell);
    if (alive && cell->val == 1) hits++;
    if (!alive) hits++; else cell->val = 2;

    if (i <= 4 && a[i] > 100000) hits++;
    int late = (i <= 4) ? a[i] : -1;
    if (i < 4 ||
        a[i] > 100000)
        hits++;
    if (cell != NULL && cell->val == 100000) hits++;
    printf("%d %d %d\n", hits, x, ok + (late == 100000));
    return 0;
}
