/* A recording window opening inside make(): a block a caller's line allocated sits only
 * in that line's temporaries (both argument orders, as the ABI evaluates them). */
#include <stdlib.h>
#include <string.h>

struct pair {
    char *left;
    char *right;
};

static char *make(const char *text) {
    char *copy = malloc(strlen(text) + 1);
    strcpy(copy, text);
    return copy;
}

static struct pair *both(char *left, char *right) {
    struct pair *p = malloc(sizeof *p);
    p->left = left;
    p->right = right;
    return p;
}

int main(void) {
    char *lost_early = strdup("early");
    lost_early = NULL; /* dropped before the window */
    struct pair *a = both(strdup("x"), make("y"));
    struct pair *b = both(make("z"), strdup("w"));
    char *lost_late = strdup("late");
    lost_late = NULL; /* dropped inside the window */
    free(a->left);
    free(a->right);
    free(a);
    free(b->left);
    free(b->right);
    free(b);
    return 0;
}
