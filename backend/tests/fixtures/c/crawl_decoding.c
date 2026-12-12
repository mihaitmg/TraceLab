/* Member kinds the crawl decodes from raw bytes, and a list linked through const pointers. */
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <uchar.h>
#include <wchar.h>

typedef long long count_t;
enum colour { RED, GREEN = 7 };

struct item {
    const struct item *next;
    volatile struct item *peer;
    short small;
    unsigned short usmall;
    int whole;
    unsigned int uwhole;
    count_t big;
    uint64_t ubig;
    int8_t tiny;
    wchar_t wide;
    char16_t c16;
    char32_t c32;
    bool flag;
    enum colour colour;
    unsigned int bits : 3;
    double ratio;
    char name[6];
    char *label;
    int *counter;
    void *opaque;
    float *weights;
    int (*callback)(int);
};

static int twice(int x) { return 2 * x; }

int main(void) {
    struct item *items = calloc(3, sizeof *items);
    static int counter = 5;
    static float weight = 1.5f;
    for (int i = 0; i < 3; i++) {
        items[i].next = i < 2 ? &items[i + 1] : NULL;
        items[i].peer = &items[(i + 2) % 3];
        items[i].small = (short)(-300 * (i + 1));
        items[i].usmall = (unsigned short)(65000 + i);
        items[i].whole = -70000 * (i + 1);
        items[i].uwhole = 4000000000u + (unsigned)i;
        items[i].big = -5000000000LL * (i + 1);
        items[i].ubig = 18000000000000000000ull + (uint64_t)i;
        items[i].tiny = (int8_t)(-5 - i);
        items[i].wide = L'w';
        items[i].c16 = u'x';
        items[i].c32 = U'y';
        items[i].flag = i % 2 == 0;
        items[i].colour = i ? GREEN : RED;
        items[i].bits = (unsigned)(5 + i) & 7u;
        items[i].ratio = 0.25 * i;
        items[i].name[0] = (char)('a' + i);
        items[i].label = "lbl";
        items[i].counter = &counter;
        items[i].opaque = items;
        items[i].weights = &weight;
        items[i].callback = twice;
    }
    const struct item *head = items;
    items = NULL;
    int sum = head->next->whole; /* stop here */
    free((void *)head);
    return sum == 0;
}
