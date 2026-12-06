/* Route planner: a heap adjacency-list graph, BFS over a linked queue of heap nodes,
 * a Bellman-Ford DP table, a recursive route printer, then every block is freed. */
#include <stdio.h>
#include <stdlib.h>

#define V 5
#define ROUNDS 4
#define INF 999

struct Edge {
    int to;
    int weight;
    struct Edge *next;
};

struct Graph {
    int vertices;
    int edges;
    int total_weight;
    struct Edge **adj;
};

struct QNode {
    int vertex;
    struct QNode *next;
};

struct Queue {
    struct QNode *head;
    struct QNode *tail;
};

struct Graph *make_graph(int vertices) {
    struct Graph *g = malloc(sizeof(struct Graph));
    if (g == NULL)
        return NULL;
    g->vertices = vertices;
    g->edges = 0;
    g->total_weight = 0;
    g->adj = calloc(vertices, sizeof(struct Edge *));
    if (g->adj == NULL) {
        free(g);
        return NULL;
    }
    return g;
}

void add_edge(struct Graph *g, int from, int to, int weight) {
    struct Edge *e = malloc(sizeof(struct Edge));
    e->to = to;
    e->weight = weight;
    e->next = g->adj[from];
    g->adj[from] = e;
    g->edges++;
    g->total_weight += weight;
}

void enqueue(struct Queue *q, int vertex) {
    struct QNode *node = malloc(sizeof(struct QNode));
    node->vertex = vertex;
    node->next = NULL;
    if (q->tail != NULL)
        q->tail->next = node;
    else
        q->head = node;
    q->tail = node;
}

int dequeue(struct Queue *q) {
    struct QNode *front = q->head;
    int vertex = front->vertex;
    q->head = front->next;
    if (q->head == NULL)
        q->tail = NULL;
    free(front);
    return vertex;
}

/* Visit order, hop counts and the BFS tree (parent[]); seen is a vertex bitmask. */
int bfs(const struct Graph *g, int source, int order[], int hops[], int parent[], unsigned *seen) {
    struct Queue q = {NULL, NULL};
    int visited = 0;
    *seen = 1u << source;
    hops[source] = 0;
    enqueue(&q, source);
    while (q.head != NULL) {
        int u = dequeue(&q);
        order[visited++] = u;
        for (struct Edge *e = g->adj[u]; e != NULL; e = e->next) {
            int v = e->to;
            if (*seen & (1u << v))
                continue;
            *seen |= 1u << v;
            hops[v] = hops[u] + 1;
            parent[v] = u;
            enqueue(&q, v);
        }
    }
    return visited;
}

/* Prints source -> ... -> v by climbing the BFS tree; returns the edge count. */
int print_route(const int parent[], int v) {
    if (parent[v] < 0) {
        printf("%d", v);
        return 0;
    }
    int depth = print_route(parent, parent[v]) + 1;
    printf(" -> %d", v);
    return depth;
}

void free_graph(struct Graph *g) {
    for (int u = 0; u < g->vertices; u++) {
        struct Edge *e = g->adj[u];
        while (e != NULL) {
            struct Edge *next = e->next;
            free(e);
            e = next;
        }
    }
    free(g->adj);
    free(g);
}

int main(void) {
    int order[V], hops[V], parent[V];
    int dp[ROUNDS][V];
    unsigned seen = 0;
    for (int i = 0; i < V; i++) {
        order[i] = -1;
        hops[i] = -1;
        parent[i] = -1;
    }
    struct Graph *g = make_graph(V);
    if (g == NULL) {
        fprintf(stderr, "out of memory\n");
        return 1;
    }
    add_edge(g, 0, 1, 4);
    add_edge(g, 0, 2, 1);
    add_edge(g, 2, 1, 2);
    add_edge(g, 1, 3, 5);
    add_edge(g, 2, 3, 8);
    add_edge(g, 3, 4, 3);
    int reached = bfs(g, 0, order, hops, parent, &seen);

    /* dp[k][v]: cheapest cost to reach v from 0 using at most k edges. */
    for (int v = 0; v < V; v++)
        dp[0][v] = v == 0 ? 0 : INF;
    for (int k = 1; k < ROUNDS; k++) {
        for (int v = 0; v < V; v++)
            dp[k][v] = dp[k - 1][v];
        for (int u = 0; u < V; u++)
            for (struct Edge *e = g->adj[u]; e != NULL; e = e->next) {
                int v = e->to;
                if (dp[k - 1][u] + e->weight < dp[k][v])
                    dp[k][v] = dp[k - 1][u] + e->weight;
            }
    }

    int target = V - 1;
    if (hops[target] < 0) {
        printf("vertex %d is unreachable\n", target);
    } else {
        printf("route: ");
        int edges = print_route(parent, target);
        printf(" (%d edges, cost %d)\n", edges, dp[ROUNDS - 1][target]);
    }
    double mean_hops = 0.0;
    for (int i = 0; i < reached; i++)
        mean_hops += hops[order[i]];
    mean_hops /= reached;
    float mean_weight = (float)g->total_weight / g->edges;
    printf("reached=%d seen=0x%x mean_hops=%.2f mean_weight=%.3f\n", reached, seen, mean_hops, mean_weight);
    free_graph(g);
    return 0;
}
