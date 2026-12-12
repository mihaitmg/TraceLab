/* Far more allocator events than one journal lap holds (the count comes from stdin),
 * then one dropped block: the ledger must stay exact across every spilled lap. */
#include <stdio.h>
#include <stdlib.h>

static void churn(int n) {
    for (int i = 0; i < n; i++) {
        free(malloc(16));
    }
}

int main(void) {
    int n = 0;
    if (scanf("%d", &n) != 1) {
        return 1;
    }
    churn(n);
    char *kept = malloc(32);
    kept[0] = 1;
    kept = NULL;
    return 0;
}
