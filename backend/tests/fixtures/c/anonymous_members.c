/* Unnamed members: a heap struct shows them, a caller's one holds the only pointer. */
#include <stdlib.h>

struct Shape {
    int kind;
    union {
        int radius;
        int side;
    };
    struct {
        int x;
        int y;
    } corner[2];
    struct {
        int red;
        int blue;
    };
};

struct Holder {
    int count;
    struct {
        char *text;
    };
};

static int visit(struct Shape *shape, int held) {
    shape->red = 5;
    shape->blue = 6;
    return held + shape->kind;
}

int main(void) {
    struct Holder held = {0};
    struct Shape *shape = calloc(1, sizeof *shape);
    if (!shape) {
        return 1;
    }
    held.text = malloc(8);
    held.count = 1;
    shape->kind = 1;
    shape->radius = 2;
    shape->corner[0].x = 3;
    shape->corner[1].y = 4;
    int seen = visit(shape, held.count);
    free(held.text);
    free(shape);
    return seen == 2 ? 0 : 1;
}
