/* Live heap structs whose pointer members look like tcache metadata: cursors that are not
   8-byte aligned, and a first member `next` in page 0x410, where (chunk >> 12) ^ next is
   itself a plausible chunk address. */
#include <stdlib.h>
#include <string.h>

struct IntCursor {
    int left;
    int *at;
};
struct Scanner {
    const char *at;
    int seen;
};
struct Link {
    struct Link *next;
    int key;
};

static int ints(void) {
    int *data = calloc(4, sizeof *data);
    struct IntCursor *cur = malloc(sizeof *cur);
    cur->left = 4;
    cur->at = data;
    cur->at = &data[1];
    cur->left = 3;
    int sum = *cur->at + cur->left;
    free(cur);
    free(data);
    return sum;
}

static int text(void) {
    char *buffer = malloc(40);
    memset(buffer, 'a', 39);
    buffer[39] = '\0';
    struct Scanner *scan = malloc(sizeof *scan);
    scan->seen = 0;
    scan->at = buffer;
    while (*scan->at != '\0')
        scan->at++;
    int length = (int)(scan->at - buffer);
    free(scan);
    free(buffer);
    return length;
}

static int links(void) {
    char *filler = malloc(0x10000);
    struct Link *first = malloc(sizeof *first);
    first->next = NULL;
    first->key = 1;
    struct Link *second = malloc(sizeof *second);
    second->next = NULL;
    second->key = 2;
    first->next = second;
    first->key = 3;
    int sum = first->key + first->next->key;
    free(second);
    free(first);
    free(filler);
    return sum;
}

int main(void) {
    int total = ints();
    total += text();
    total += links();
    return total == 47 ? 0 : 1;
}
