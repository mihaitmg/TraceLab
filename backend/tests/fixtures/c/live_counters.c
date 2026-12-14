/* Live heap structs whose first member counts through the number of the page they sit in,
   the value glibc writes there when it frees a chunk into an empty tcache bin. */
#include <stdint.h>
#include <stdlib.h>

struct Ticket {
    int id;
    struct Ticket *next;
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

static int page_of(void *block) {
    return (int)((uintptr_t)block >> 12);
}

int main(void) {
    struct Ticket *ticket = calloc(1, sizeof *ticket);
    struct Counts *counts = calloc(1, sizeof *counts);
    struct Mean *mean = calloc(1, sizeof *mean);
    ticket->id = page_of(ticket) - 2;
    counts->seen = page_of(counts) - 2;
    counts->late = 7;
    mean->count = page_of(mean) - 2;
    mean->total = 2.5;
    for (int i = 0; i < 4; i++) {
        ticket->id++;
        counts->seen++;
        mean->count++;
    }
    int rest = ticket->id + counts->seen + (int)mean->count;
    rest -= page_of(ticket) + page_of(counts) + page_of(mean);
    free(mean);
    free(counts);
    free(ticket);
    return rest - 6;
}
