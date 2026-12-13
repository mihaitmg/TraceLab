#include <stdio.h>

int show(int v) {
    printf("v=%d\n", v);
    return v;
}

int _twice(int x) {
    int doubled = x * 2;
    return doubled;
}

int main(void) {
    int r = show(_twice(3));
    return r == 6 ? 0 : 1;
}
