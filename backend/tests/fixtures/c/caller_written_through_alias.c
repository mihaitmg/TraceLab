/* A callee writes a caller's local through a pointer stored in a struct. The address
 * is taken inside a macro, so no `&total` appears in main's text: only a live read of
 * main's frame sees the new value while bump is still running. */
#include <stdio.h>

#define REF(v) (&(v))

struct Counter {
    int *slot;
};

static void bump(struct Counter *c) {
    *c->slot += 5;
    int after = *c->slot;
    printf("after=%d\n", after);
}

int main(void) {
    int total = 0;
    struct Counter counter = {REF(total)};
    bump(&counter);
    printf("total=%d\n", total);
    return 0;
}
