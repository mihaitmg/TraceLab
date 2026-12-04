/* Union-find over a parent array with path halving: a forest of self-indexed slots. */
#include <stdio.h>

int find(int parent[], int x) {
    while (x != parent[x]) {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    return x;
}

void unite(int parent[], int a, int b) {
    int ra = find(parent, a);
    int rb = find(parent, b);
    if (ra != rb)
        parent[rb] = ra;
}

int main(void) {
    int parent[8];
    for (int i = 0; i < 8; i++)
        parent[i] = i;
    unite(parent, 0, 1);
    unite(parent, 2, 3);
    unite(parent, 1, 3);
    unite(parent, 4, 5);
    unite(parent, 6, 7);
    unite(parent, 5, 7);
    printf("find(3)=%d find(7)=%d\n", find(parent, 3), find(parent, 7));
    return 0;
}
