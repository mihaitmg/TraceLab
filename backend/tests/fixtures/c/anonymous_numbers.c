/* Unnamed and untagged members without pointers hide nothing: the leak is certain. */
#include <stdlib.h>

struct Number {
    int tag;
    union {
        long whole;
        double real;
    };
    union {
        int bits;
        float value;
    } raw;
};

int main(void) {
    struct Number number = {0};
    char *lost = malloc(8);
    number.whole = 3;
    number.raw.bits = 4;
    lost = NULL;
    number.tag = lost == NULL;
    return number.tag - 1;
}
