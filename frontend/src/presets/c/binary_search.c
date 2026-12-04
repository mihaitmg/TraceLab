/* Binary search: low, mid and high cursors converge on the target. */
#include <stdio.h>

int binary_search(int sorted[], int n, int target) {
    int low = 0;
    int high = n - 1;
    while (low <= high) {
        int mid = low + (high - low) / 2;
        if (sorted[mid] == target)
            return mid;
        if (sorted[mid] < target)
            low = mid + 1;
        else
            high = mid - 1;
    }
    return -1;
}

int main(void) {
    int sorted[12] = {2, 5, 8, 12, 16, 23, 38, 56, 72, 91, 104, 120};
    int at = binary_search(sorted, 12, 72);
    int missing = binary_search(sorted, 12, 7);
    printf("72 at %d, 7 at %d\n", at, missing);
    return 0;
}
