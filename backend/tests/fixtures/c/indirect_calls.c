#include <stdio.h>
#include <stdlib.h>

struct Ops {
    int (*run)(int);
    void (*free)(int *);
};

static int twice(int n) {
    return n * 2;
}

static void wipe(int *p) {
    *p = 0;
}

static int (*pick(void))(int) {
    return twice;
}

static int by_value(const void *a, const void *b) {
    return *(const int *)a - *(const int *)b;
}

int main(void) {
    int (*hook)(int) = twice;
    int (*table[2])(int) = {twice, twice};
    struct Ops own = {twice, wipe};
    struct Ops *ops = &own;
    int values[3] = {3, 1, 2};
    int sum = 0;
    sum += (*hook)(1);
    sum += hook(2);
    sum += table[1](3);
    sum += (*ops->run)(4);
    sum += (ops->run)(5);
    sum += pick()(6);
    ops->free(&values[0]);
    int (*out)(const char *) = puts;
    (*out)("out");
    for (int i = 0; i < 40; i++) (*out)("loop");
    void *(*get)(size_t) = malloc;
    void (*drop)(void *) = free;
    void *block = (*get)(16);
    (*drop)(block);
    void (*sorter)(void *, size_t, size_t, int (*)(const void *, const void *)) = qsort;
    (*sorter)(values, 3, sizeof values[0], by_value);
    printf("%d %d %d\n", sum, values[0], values[2]);
    return 0;
}
