#include <stdio.h>

int find(int parent[], int x) {
    while (x != parent[x])
        x = parent[x];
    return x;
}

void unite(int parent[], int a, int b) {
    int ra = find(parent, a);
    int rb = find(parent, b);
    if (ra != rb)
        parent[rb] = ra;
}

int main(void) {
    int parent[6];
    for (int i = 0; i < 6; i++)
        parent[i] = i;
    unite(parent, 0, 1);
    unite(parent, 2, 3);
    unite(parent, 1, 3);
    unite(parent, 4, 5);
    printf("root(3)=%d\n", find(parent, 3));
    return 0;
}
