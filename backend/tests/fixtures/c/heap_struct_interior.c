#include <stdio.h>
#include <stdlib.h>

struct Stats {
    int hits;
    int misses;
    struct Stats *next;
};

struct Bag {
    int count;
    int items[4];
    char name[16];
};

int main(void) {
    struct Stats *stats = malloc(sizeof *stats);
    stats->hits = 3;
    stats->misses = 4;
    stats->next = malloc(sizeof *stats->next);
    stats->next->hits = 5;
    stats->next->misses = 6;
    stats->next->next = NULL;
    struct Bag *bag = malloc(sizeof *bag);
    bag->count = 4;
    bag->name[0] = '\0';

    int *first = &stats->hits;
    first[0] += 1;
    int *second = &stats->misses;
    second[0] += 1;
    int *deep = &stats->next->misses;
    deep[0] += 1;
    int *items = bag->items;
    for (int i = 0; i < bag->count; ++i)
        items[i] = 10 * i;

    int *plain = malloc(sizeof *plain * 6);
    for (int i = 0; i < 6; ++i)
        plain[i] = i;
    int *tail = plain + 4;
    tail[0] += 1;

    printf("%d %d %d %d %d\n", stats->hits, stats->misses, stats->next->misses, items[3], tail[0]);
    free(plain);
    free(bag);
    free(stats->next);
    free(stats);
    return 0;
}
