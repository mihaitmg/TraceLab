/* Live packed structs: their own `next` is legally misaligned. Sixteen links of nine bytes
   end in every hex digit, so one of them decodes to a chunk address whatever the page. */
#include <stdlib.h>

struct __attribute__((packed)) Rec {
    struct Rec *next;
    char v;
};

int main(void) {
    struct Rec *pool = calloc(17, sizeof *pool);
    struct Rec *head = NULL;
    int total = 0;
    for (int i = 16; i >= 0; i--) {
        struct Rec *cur = &pool[i];
        cur->v = 1;
        cur->next = head;
        head = cur;
        total += cur->v;
    }
    free(pool);
    return total - 17;
}
