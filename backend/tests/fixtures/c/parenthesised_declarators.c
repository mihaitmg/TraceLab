#include <stdio.h>

static int up(int x) {
    return x + 1;
}

/* The numbers in a declarator are dimensions, never subscripts. */
int main(void) {
    int (*ft[2])(int) = {up, up};
    int q[4] = {0};
    int (*pa[3])[4] = {&q, &q, &q};
    int (*late[1])(int) = {ft[0]};
    int n = 2;
    int seen = (*pa[n])[0] + late[0](0) + ft[1](0);
    seen += pa[n + 1] != NULL;
    return seen * 0;
}
