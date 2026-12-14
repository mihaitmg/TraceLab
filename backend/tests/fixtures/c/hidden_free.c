/* Blocks released through glibc's own `free`, which no --wrap can redirect. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>

struct Link {
    struct Link *next;
    int key;
};
struct Tagged {
    int id;
    int kind;
    struct Tagged *next;
};
struct Counts {
    int seen;
    int kept;
    int lost;
    int late;
};
struct Mean {
    long count;
    double total;
};

int main(void) {
    void (*quiet_free)(void *) = (void (*)(void *))dlsym(RTLD_DEFAULT, "free");
    struct Link *a = malloc(sizeof *a);
    struct Link *b = malloc(sizeof *b);
    struct Tagged *c = malloc(sizeof *c);
    a->next = NULL;
    a->key = 1;
    b->next = NULL;
    b->key = 2;
    c->id = 5;
    c->kind = 0;
    c->next = NULL;
    struct Counts *d = malloc(sizeof *d);
    struct Mean *e = malloc(sizeof *e);
    d->seen = 1;
    d->kept = 2;
    d->lost = 3;
    d->late = 4;
    e->count = 1;
    e->total = 2.5;
    quiet_free(a);
    quiet_free(b);
    quiet_free(c);
    quiet_free(d);
    quiet_free(e);
    return 0;
}
