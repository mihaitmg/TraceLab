/* First calls into libc (malloc, printf, free): with lazy binding each one goes
 * through the dynamic loader's resolver inside main. */
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int *squares = malloc(16 * sizeof *squares);
    if (squares == NULL) {
        return 1;
    }
    for (int i = 0; i < 16; i++) {
        squares[i] = i * i;
    }
    printf("%d\n", squares[15]);
    free(squares);
    return 0;
}
