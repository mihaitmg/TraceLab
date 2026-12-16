#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CAP 10

struct Node {
    int value;
    struct Node *next;
};

int main(void) {
    int n = 5;
    int *product = malloc(sizeof(int) * n);
    double *deref = malloc(sizeof *deref * n);
    long *literal = malloc(3 * sizeof(long));
    int *zeroed = calloc(4, sizeof(int));
    short *macro = (short *)malloc(sizeof(short) * CAP);
    int *bare = malloc(sizeof(int) * 2);
    char *text = strdup("tracelab");
    void *opaque = malloc(16);
    int *tiny = malloc(3);
    int *none = NULL;
    struct Node *head = malloc(sizeof *head);
    head->value = 1;
    head->next = malloc(sizeof *head->next);
    head->next->value = 2;
    head->next->next = NULL;

    for (int i = 0; i < n; ++i) {
        product[i] = 2 * i;
        deref[i] = i + 0.5;
    }
    literal[0] = 10;
    literal[1] = 11;
    literal[2] = 12;
    zeroed[3] = 9;
    for (int k = 0; k < CAP; ++k)
        macro[k] = (short)(k * k);
    bare[0] = 7;
    bare[1] = 8;

    int *grown = realloc(bare, sizeof(int) * 6);
    for (int j = 2; j < 6; ++j)
        grown[j] = 10 * j;
    int *shrunk = realloc(grown, sizeof *shrunk * 3);
    shrunk[2] += 1;

    int *middle = product + 2;
    middle[0] += 100;

    long total = product[2] + (long)deref[1] + literal[2] + zeroed[3] + macro[9] + shrunk[2];
    total += head->next->value + (long)strlen(text) + (tiny != NULL) + (opaque != NULL);
    total += (none == NULL);
    printf("total=%ld\n", total);

    free(product);
    total -= 1;
    free(deref);
    free(literal);
    free(zeroed);
    free(macro);
    free(shrunk);
    free(text);
    free(opaque);
    free(tiny);
    free(head->next);
    free(head);
    return total > 0 ? 0 : 1;
}
