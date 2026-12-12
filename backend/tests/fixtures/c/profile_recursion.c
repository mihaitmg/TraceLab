/* Self recursion (fib), mutual recursion (is_even/is_odd) and an iterative helper. */
#include <stdio.h>

static int is_odd(unsigned n);

static long fib(int n) {
    return n < 2 ? n : fib(n - 1) + fib(n - 2);
}

static int is_even(unsigned n) {
    return n == 0 ? 1 : is_odd(n - 1);
}

static int is_odd(unsigned n) {
    return n == 0 ? 0 : is_even(n - 1);
}

static long sum_to(long n) {
    long total = 0;
    for (long i = 1; i <= n; i++)
        total += i;
    return total;
}

int main(void) {
    long f = fib(20);
    int even = is_even(501);
    long s = sum_to(1000);
    printf("%ld %d %ld\n", f, even, s);
    return 0;
}
