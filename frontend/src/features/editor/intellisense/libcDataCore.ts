/**
 * `<stdlib.h>`, `<stddef.h>`, `<stdbool.h>`, `<stdarg.h>`, `<assert.h>`, `<errno.h>` and
 * `<time.h>`. Left out: `system` (needs a shell, which the sandbox blocks), the multibyte and
 * wide-character conversions, and names reserved with a leading underscore.
 */

import { COMMON, constant, fn, type LibcSymbol, macro, type } from "./libcEntry";

export const LIBC_CORE: readonly LibcSymbol[] = [
  // <stdlib.h>: types and constants
  type("stdlib.h", "div_t", "Result of div: int members quot and rem."),
  type("stdlib.h", "ldiv_t", "Result of ldiv: long members quot and rem."),
  type("stdlib.h", "lldiv_t", "Result of lldiv: long long members quot and rem."),
  constant("stdlib.h", "RAND_MAX", "Largest value rand() returns."),
  constant("stdlib.h", "EXIT_SUCCESS", "Successful exit status."),
  constant("stdlib.h", "EXIT_FAILURE", "Unsuccessful exit status."),
  // numeric conversion
  fn("stdlib.h", "int atoi(const char *str)", "Converts a string to int; no error reporting."),
  fn("stdlib.h", "long atol(const char *str)", "Converts a string to long; no error reporting."),
  fn("stdlib.h", "long long atoll(const char *str)", "Converts a string to long long; no error reporting."),
  fn("stdlib.h", "double atof(const char *str)", "Converts a string to double; no error reporting."),
  fn("stdlib.h", "long strtol(const char *str, char **endptr, int base)", "Converts a string to long in the given base, reporting the end."),
  fn("stdlib.h", "long long strtoll(const char *str, char **endptr, int base)", "Converts a string to long long in the given base, reporting the end."),
  fn("stdlib.h", "unsigned long strtoul(const char *str, char **endptr, int base)", "Converts a string to unsigned long in the given base, reporting the end."),
  fn("stdlib.h", "unsigned long long strtoull(const char *str, char **endptr, int base)", "Converts a string to unsigned long long in the given base, reporting the end."),
  fn("stdlib.h", "double strtod(const char *str, char **endptr)", "Converts a string to double, reporting where parsing stopped."),
  fn("stdlib.h", "float strtof(const char *str, char **endptr)", "Converts a string to float, reporting where parsing stopped."),
  fn("stdlib.h", "long double strtold(const char *str, char **endptr)", "Converts a string to long double, reporting where parsing stopped."),
  // pseudo-random numbers
  fn("stdlib.h", "int rand(void)", "Returns a pseudo-random int in [0, RAND_MAX]."),
  fn("stdlib.h", "void srand(unsigned int seed)", "Seeds the rand() generator."),
  // memory management
  fn("stdlib.h", "void *malloc(size_t size)", "Allocates size bytes of uninitialized memory; NULL on failure."),
  fn("stdlib.h", "void *calloc(size_t nmemb, size_t size)", "Allocates zeroed memory for nmemb objects of size bytes."),
  fn("stdlib.h", "void *realloc(void *ptr, size_t size)", "Resizes an allocation, moving it if needed; NULL on failure."),
  fn("stdlib.h", "void *aligned_alloc(size_t alignment, size_t size)", "Allocates size bytes aligned to alignment; size must be a multiple of it."),
  fn("stdlib.h", "void free(void *ptr)", "Releases memory from malloc, calloc or realloc; free(NULL) does nothing."),
  // program termination and environment
  fn("stdlib.h", "void exit(int status)", "Terminates the program after running atexit handlers and flushing streams."),
  fn("stdlib.h", "int atexit(void (*func)(void))", "Registers a function to run at normal program termination; 0 on success."),
  fn("stdlib.h", "void quick_exit(int status)", "Terminates after running at_quick_exit handlers, without flushing streams."),
  fn("stdlib.h", "int at_quick_exit(void (*func)(void))", "Registers a function to run at quick_exit; 0 on success."),
  fn("stdlib.h", "void abort(void)", "Terminates the program abnormally."),
  fn("stdlib.h", "char *getenv(const char *name)", "Value of an environment variable; NULL when unset."),
  // searching and sorting
  fn("stdlib.h", "void qsort(void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))", "Sorts an array of nmemb objects with a comparison function."),
  fn("stdlib.h", "void *bsearch(const void *key, const void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))", "Binary-searches a sorted array; NULL when the key is absent."),
  // integer arithmetic
  fn("stdlib.h", "int abs(int n)", "Absolute value of an int."),
  fn("stdlib.h", "long labs(long n)", "Absolute value of a long."),
  fn("stdlib.h", "long long llabs(long long n)", "Absolute value of a long long."),
  fn("stdlib.h", "div_t div(int numer, int denom)", "Quotient and remainder of numer / denom in one call."),
  fn("stdlib.h", "ldiv_t ldiv(long numer, long denom)", "Quotient and remainder of two longs in one call."),
  fn("stdlib.h", "lldiv_t lldiv(long long numer, long long denom)", "Quotient and remainder of two long longs in one call."),
  // <stddef.h>
  type(COMMON, "size_t", "Unsigned integer type of sizeof results and object sizes."),
  constant(COMMON, "NULL", "Null pointer constant."),
  type("stddef.h", "ptrdiff_t", "Signed integer type of the difference of two pointers."),
  type("stddef.h", "max_align_t", "Type whose alignment is the strictest of all scalar types."),
  type("stddef.h stdlib.h", "wchar_t", "Integer type able to hold any wide character code."),
  macro("stddef.h", "offsetof", "Byte offset of a member within a struct type.", "size_t offsetof(type, member)"),
  // <stdbool.h>
  type("stdbool.h", "bool", "Boolean type (_Bool)."),
  constant("stdbool.h", "true", "Boolean true (1)."),
  constant("stdbool.h", "false", "Boolean false (0)."),
  // <stdarg.h>
  type("stdarg.h", "va_list", "State of a traversal of variadic arguments."),
  macro("stdarg.h", "va_start", "Starts traversing the arguments after last, the final named parameter.", "void va_start(va_list ap, last)"),
  macro("stdarg.h", "va_arg", "Next variadic argument, read as type (after default promotions).", "type va_arg(va_list ap, type)"),
  macro("stdarg.h", "va_end", "Ends a traversal begun by va_start or va_copy.", "void va_end(va_list ap)"),
  macro("stdarg.h", "va_copy", "Copies the traversal state of src into dest.", "void va_copy(va_list dest, va_list src)"),
  // <assert.h>
  macro("assert.h", "assert", "Aborts with a diagnostic when expression is zero, unless NDEBUG is defined.", "void assert(int expression)"),
  macro("assert.h", "static_assert", "Compile-time assertion; message must be a string literal.", "void static_assert(int expression, const char *message)"),
  // <errno.h>
  macro("errno.h", "errno", "Error number set by library functions (int lvalue)."),
  constant("errno.h", "EDOM", "Error number: argument outside a math function's domain."),
  constant("errno.h", "ERANGE", "Error number: result out of range."),
  constant("errno.h", "EILSEQ", "Error number: illegal byte sequence."),
  constant("errno.h", "ENOENT", "Error number: no such file or directory (POSIX)."),
  constant("errno.h", "EACCES", "Error number: permission denied (POSIX)."),
  constant("errno.h", "EEXIST", "Error number: file exists (POSIX)."),
  constant("errno.h", "EBADF", "Error number: bad file descriptor (POSIX)."),
  constant("errno.h", "EINVAL", "Error number: invalid argument (POSIX)."),
  constant("errno.h", "ENOMEM", "Error number: not enough memory (POSIX)."),
  // <time.h>
  type("time.h", "time_t", "Arithmetic type of calendar time."),
  type("time.h", "clock_t", "Arithmetic type of processor time."),
  constant("time.h", "CLOCKS_PER_SEC", "Number of clock() ticks per second."),
  constant("time.h", "TIME_UTC", "Time base for timespec_get: UTC."),
  fn("time.h", "time_t time(time_t *timer)", "Current calendar time; also stored in *timer when timer is not NULL."),
  fn("time.h", "clock_t clock(void)", "Processor time used by the program, in CLOCKS_PER_SEC units."),
  fn("time.h", "double difftime(time_t end, time_t start)", "Difference end - start in seconds."),
  fn("time.h", "int timespec_get(struct timespec *ts, int base)", "Stores the current time of base (TIME_UTC) in *ts; base on success, 0 on failure."),
  fn("time.h", "time_t mktime(struct tm *timeptr)", "Converts broken-down local time to calendar time, normalizing its fields."),
  fn("time.h", "struct tm *localtime(const time_t *timer)", "Converts calendar time to broken-down local time, in static storage."),
  fn("time.h", "struct tm *gmtime(const time_t *timer)", "Converts calendar time to broken-down UTC, in static storage."),
  fn("time.h", "char *asctime(const struct tm *timeptr)", "Broken-down time as text like \"Sun Sep 16 01:03:52 1973\\n\", in static storage."),
  fn("time.h", "char *ctime(const time_t *timer)", "asctime(localtime(timer)): calendar time as local-time text, in static storage."),
  fn("time.h", "size_t strftime(char *str, size_t maxsize, const char *format, const struct tm *timeptr)", "Formats broken-down time into str; returns its length, 0 when it does not fit."),
];
