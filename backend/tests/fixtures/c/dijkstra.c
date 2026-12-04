#include <limits.h>
#include <stdio.h>
#include <stdlib.h>

struct Edge {
    int to;
    int weight;
    struct Edge *next;
};

struct Graph {
    int V;
    struct Edge **adj;
};

struct Graph *make_graph(int V) {
    struct Graph *g = malloc(sizeof(struct Graph));
    g->V = V;
    g->adj = calloc(V, sizeof(struct Edge *));
    return g;
}

void add_edge(struct Graph *g, int from, int to, int weight) {
    struct Edge *e = malloc(sizeof(struct Edge));
    e->to = to;
    e->weight = weight;
    e->next = g->adj[from];
    g->adj[from] = e;
}

int min_unvisited(int dist[], int visited[], int n) {
    int best = -1;
    for (int k = 0; k < n; k++)
        if (!visited[k] && (best == -1 || dist[k] < dist[best]))
            best = k;
    return best;
}

int main(void) {
    int n = 4;
    struct Graph *g = make_graph(n);
    add_edge(g, 0, 1, 4);
    add_edge(g, 0, 2, 1);
    add_edge(g, 2, 1, 2);
    add_edge(g, 1, 3, 5);
    add_edge(g, 2, 3, 8);

    int dist[4];
    int visited[4];
    for (int i = 0; i < n; i++) {
        dist[i] = INT_MAX;
        visited[i] = 0;
    }
    dist[0] = 0;
    for (int round = 0; round < n; round++) {
        int u = min_unvisited(dist, visited, n);
        visited[u] = 1;
        for (struct Edge *e = g->adj[u]; e != NULL; e = e->next) {
            int v = e->to;
            int alt = dist[u] + e->weight;
            if (alt < dist[v])
                dist[v] = alt;
        }
    }
    printf("dist3=%d\n", dist[3]);
    return 0;
}
