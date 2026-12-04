/* Lomuto quicksort: the pivot badge marks the slot its value was loaded from. */
#include <stdio.h>

void swap(int *a, int *b) {
    int t = *a;
    *a = *b;
    *b = t;
}

int partition(int arr[], int low, int high) {
    int pivot = arr[high];
    int i = low - 1;
    for (int j = low; j < high; j++) {
        if (arr[j] < pivot) {
            i++;
            swap(&arr[i], &arr[j]);
        }
    }
    swap(&arr[i + 1], &arr[high]);
    return i + 1;
}

void quick_sort(int arr[], int low, int high) {
    if (low < high) {
        int p = partition(arr, low, high);
        quick_sort(arr, low, p - 1);
        quick_sort(arr, p + 1, high);
    }
}

int main(void) {
    int data[8] = {38, 27, 43, 3, 9, 82, 10, 19};
    quick_sort(data, 0, 7);
    for (int k = 0; k < 8; k++)
        printf("%d ", data[k]);
    printf("\n");
    return 0;
}
