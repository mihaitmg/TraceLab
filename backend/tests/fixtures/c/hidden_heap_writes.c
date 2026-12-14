#include <stdlib.h>
#include <string.h>

/* Every block is stored in raw memory through an lvalue that names no pointer, then
   dropped by its local: none is ever lost. */
int main(void) {
    void *raw = malloc(7 * sizeof(void *));
    memset(raw, 0, 7 * sizeof(void *));
    void **slots = raw;
    void ***view = &slots;
    void *block = malloc(8);
    slots[5] = block;
    block = NULL;
    int quiet = 0;

    block = malloc(16);
    quiet = 1;
    quiet = 2;
    ((void **)raw)[0] = block;
    block = NULL;
    quiet = 3;

    block = malloc(24);
    quiet = 4;
    quiet = 5;
    *(slots + 1) = block;
    block = NULL;
    quiet = 6;

    block = malloc(32);
    quiet = 7;
    quiet = 8;
    *(*view + 2) = block;
    block = NULL;
    quiet = 9;

    block = malloc(40);
    quiet = 10;
    quiet = 11;
    slots[3]
        = block;
    block = NULL;
    quiet = 12;

    block = malloc(48);
    quiet = 13;
    quiet = 14;
    void *copy = slots[6] = block;
    block = NULL;
    copy = NULL;
    quiet = 15;

    for (int i = 0; i < 7; i++)
        free(slots[i]);
    free(raw);
    return quiet * 0 + (copy != NULL);
}
