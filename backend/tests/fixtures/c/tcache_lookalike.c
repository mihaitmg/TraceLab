/* Live heap structs holding exactly what glibc writes into a chunk it frees into an empty
   tcache bin: the number of the page they sit in, then a word past the user address space
   (a negative double, a negative long), as the random tcache key mostly is. */
#include <stdint.h>
#include <stdlib.h>

struct Mean {
    long count;
    double total;
};
struct Span {
    long first;
    long last;
};

int main(void) {
    struct Mean *mean = calloc(1, sizeof *mean);
    struct Span *span = calloc(1, sizeof *span);
    mean->count = (long)((uintptr_t)mean >> 12);
    mean->total = -1.5;
    span->first = (long)((uintptr_t)span >> 12);
    span->last = -1;
    mean->total -= 0.5;
    span->last -= 1;
    long sum = mean->count + span->first;
    sum += (long)mean->total + span->last;
    free(span);
    free(mean);
    return sum > 0 ? 0 : 1;
}
