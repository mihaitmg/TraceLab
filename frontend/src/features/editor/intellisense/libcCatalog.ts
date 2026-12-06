/**
 * A curated ISO C (C99/C11) library catalog: standard headers and common symbols with exact
 * prototypes and one-line docs. Prototypes omit `restrict` for readability and use
 * cppreference-style parameter names.
 */

import type { IncludeDirective } from "../../../lib/cDirectives";
import { parsePrototype } from "./declarations";
import type { FunctionDecl } from "./types";

export type LibcKind = "function" | "type" | "constant" | "macro";

export interface LibcSymbol {
  name: string;
  headers: readonly string[];
  kind: LibcKind;
  /** C prototype for functions and function-like macros; null otherwise. */
  prototype: string | null;
  doc: string;
}

export const LIBC_HEADERS: readonly string[] = [
  "stdio.h", "stdlib.h", "string.h", "stdbool.h", "stdint.h", "stddef.h", "limits.h",
  "math.h", "ctype.h", "assert.h", "errno.h", "time.h", "float.h", "inttypes.h",
];

const PROTOTYPE_NAME = /(\w+)\s*\(/;

/** A function: `headers` space-separated, the name read from the prototype. */
const fn = (headers: string, prototype: string, doc: string): LibcSymbol => ({
  name: PROTOTYPE_NAME.exec(prototype)?.[1] ?? prototype,
  headers: headers.split(" "),
  kind: "function",
  prototype,
  doc,
});
const sym = (kind: Exclude<LibcKind, "function">, headers: string, name: string, doc: string, prototype: string | null = null): LibcSymbol => ({
  name,
  headers: headers.split(" "),
  kind,
  prototype,
  doc,
});
const type = (headers: string, name: string, doc: string) => sym("type", headers, name, doc);
const constant = (headers: string, name: string, doc: string) => sym("constant", headers, name, doc);
const macro = (headers: string, name: string, doc: string, prototype: string | null = null) => sym("macro", headers, name, doc, prototype);

const COMMON = "stddef.h stdio.h stdlib.h string.h time.h";

export const LIBC_SYMBOLS: readonly LibcSymbol[] = [
  // <stdio.h>
  fn("stdio.h", "int printf(const char *format, ...)", "Writes formatted output to stdout."),
  fn("stdio.h", "int fprintf(FILE *stream, const char *format, ...)", "Writes formatted output to a stream."),
  fn("stdio.h", "int sprintf(char *str, const char *format, ...)", "Writes formatted output to a buffer, without a size limit."),
  fn("stdio.h", "int snprintf(char *str, size_t size, const char *format, ...)", "Writes at most size bytes of formatted output to a buffer."),
  fn("stdio.h", "int scanf(const char *format, ...)", "Reads formatted input from stdin; returns the number of items assigned."),
  fn("stdio.h", "int fscanf(FILE *stream, const char *format, ...)", "Reads formatted input from a stream."),
  fn("stdio.h", "int sscanf(const char *str, const char *format, ...)", "Reads formatted input from a string."),
  fn("stdio.h", "int puts(const char *s)", "Writes a string and a newline to stdout."),
  fn("stdio.h", "int putchar(int c)", "Writes one character to stdout."),
  fn("stdio.h", "int getchar(void)", "Reads one character from stdin; EOF at end of input."),
  fn("stdio.h", "char *fgets(char *str, int n, FILE *stream)", "Reads at most n - 1 characters of one line into str; NULL at end of input."),
  fn("stdio.h", "int fputs(const char *s, FILE *stream)", "Writes a string to a stream, without a newline."),
  fn("stdio.h", "int fgetc(FILE *stream)", "Reads one character from a stream; EOF at end of input."),
  fn("stdio.h", "int fputc(int c, FILE *stream)", "Writes one character to a stream."),
  fn("stdio.h", "FILE *fopen(const char *filename, const char *mode)", "Opens a file; NULL on failure."),
  fn("stdio.h", "int fclose(FILE *stream)", "Closes a stream."),
  fn("stdio.h", "size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream)", "Reads up to nmemb objects of size bytes from a stream."),
  fn("stdio.h", "size_t fwrite(const void *ptr, size_t size, size_t nmemb, FILE *stream)", "Writes nmemb objects of size bytes to a stream."),
  fn("stdio.h", "int fflush(FILE *stream)", "Flushes buffered output of a stream."),
  fn("stdio.h", "int feof(FILE *stream)", "Non-zero when the end-of-file indicator of a stream is set."),
  fn("stdio.h", "void perror(const char *s)", "Writes s and the message for errno to stderr."),
  type("stdio.h", "FILE", "Opaque type of a stream."),
  constant("stdio.h", "EOF", "Negative int returned at end of input or on error."),
  macro("stdio.h", "stdin", "Standard input stream (FILE *)."),
  macro("stdio.h", "stdout", "Standard output stream (FILE *)."),
  macro("stdio.h", "stderr", "Standard error stream (FILE *)."),
  // <stdlib.h>
  fn("stdlib.h", "void *malloc(size_t size)", "Allocates size bytes of uninitialized memory; NULL on failure."),
  fn("stdlib.h", "void *calloc(size_t nmemb, size_t size)", "Allocates zeroed memory for nmemb objects of size bytes."),
  fn("stdlib.h", "void *realloc(void *ptr, size_t size)", "Resizes an allocation, moving it if needed; NULL on failure."),
  fn("stdlib.h", "void free(void *ptr)", "Releases memory from malloc, calloc or realloc; free(NULL) does nothing."),
  fn("stdlib.h", "void exit(int status)", "Terminates the program after running atexit handlers and flushing streams."),
  fn("stdlib.h", "void abort(void)", "Terminates the program abnormally."),
  fn("stdlib.h", "int atoi(const char *str)", "Converts a string to int; no error reporting."),
  fn("stdlib.h", "long atol(const char *str)", "Converts a string to long; no error reporting."),
  fn("stdlib.h", "double atof(const char *str)", "Converts a string to double; no error reporting."),
  fn("stdlib.h", "long strtol(const char *str, char **endptr, int base)", "Converts a string to long in the given base, reporting the end."),
  fn("stdlib.h", "unsigned long strtoul(const char *str, char **endptr, int base)", "Converts a string to unsigned long in the given base."),
  fn("stdlib.h", "double strtod(const char *str, char **endptr)", "Converts a string to double, reporting where parsing stopped."),
  fn("stdlib.h", "int rand(void)", "Returns a pseudo-random int in [0, RAND_MAX]."),
  fn("stdlib.h", "void srand(unsigned int seed)", "Seeds the rand() generator."),
  fn("stdlib.h", "void qsort(void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))", "Sorts an array of nmemb objects with a comparison function."),
  fn("stdlib.h", "void *bsearch(const void *key, const void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))", "Binary-searches a sorted array; NULL when the key is absent."),
  fn("stdlib.h", "int abs(int n)", "Absolute value of an int."),
  fn("stdlib.h", "long labs(long n)", "Absolute value of a long."),
  fn("stdlib.h", "long long llabs(long long n)", "Absolute value of a long long."),
  fn("stdlib.h", "char *getenv(const char *name)", "Value of an environment variable; NULL when unset."),
  constant("stdlib.h", "RAND_MAX", "Largest value rand() returns."),
  constant("stdlib.h", "EXIT_SUCCESS", "Successful exit status."),
  constant("stdlib.h", "EXIT_FAILURE", "Unsuccessful exit status."),
  // <string.h>
  fn("string.h", "void *memcpy(void *dest, const void *src, size_t n)", "Copies n bytes; the regions must not overlap."),
  fn("string.h", "void *memmove(void *dest, const void *src, size_t n)", "Copies n bytes; the regions may overlap."),
  fn("string.h", "void *memset(void *dest, int c, size_t n)", "Fills n bytes with the byte value c."),
  fn("string.h", "int memcmp(const void *s1, const void *s2, size_t n)", "Compares n bytes; <0, 0 or >0."),
  fn("string.h", "void *memchr(const void *s, int c, size_t n)", "First byte c in the first n bytes; NULL when absent."),
  fn("string.h", "size_t strlen(const char *s)", "Length of a string, without the terminating NUL."),
  fn("string.h", "int strcmp(const char *s1, const char *s2)", "Compares two strings; <0, 0 or >0."),
  fn("string.h", "int strncmp(const char *s1, const char *s2, size_t n)", "Compares at most n characters of two strings."),
  fn("string.h", "char *strcpy(char *dest, const char *src)", "Copies a string, terminating NUL included; dest must be large enough."),
  fn("string.h", "char *strncpy(char *dest, const char *src, size_t n)", "Copies at most n characters; dest is not NUL-terminated if src is longer."),
  fn("string.h", "char *strcat(char *dest, const char *src)", "Appends src to dest."),
  fn("string.h", "char *strncat(char *dest, const char *src, size_t n)", "Appends at most n characters of src to dest, then a NUL."),
  fn("string.h", "char *strchr(const char *s, int c)", "First occurrence of c in a string; NULL when absent."),
  fn("string.h", "char *strrchr(const char *s, int c)", "Last occurrence of c in a string; NULL when absent."),
  fn("string.h", "char *strstr(const char *haystack, const char *needle)", "First occurrence of needle in haystack; NULL when absent."),
  fn("string.h", "char *strtok(char *str, const char *delim)", "Splits a string into tokens, modifying it; NULL when done."),
  fn("string.h", "char *strerror(int errnum)", "Message text for an error number."),
  // <math.h>
  fn("math.h", "double sqrt(double x)", "Square root."),
  fn("math.h", "double pow(double x, double y)", "x raised to the power y."),
  fn("math.h", "double fabs(double x)", "Absolute value of a double."),
  fn("math.h", "double floor(double x)", "Largest integer value not greater than x."),
  fn("math.h", "double ceil(double x)", "Smallest integer value not less than x."),
  fn("math.h", "double round(double x)", "Nearest integer value, halfway cases away from zero."),
  fn("math.h", "double fmod(double x, double y)", "Floating-point remainder of x / y."),
  fn("math.h", "double exp(double x)", "e raised to the power x."),
  fn("math.h", "double log(double x)", "Natural logarithm."),
  fn("math.h", "double log10(double x)", "Base-10 logarithm."),
  fn("math.h", "double log2(double x)", "Base-2 logarithm."),
  fn("math.h", "double sin(double x)", "Sine of x radians."),
  fn("math.h", "double cos(double x)", "Cosine of x radians."),
  fn("math.h", "double tan(double x)", "Tangent of x radians."),
  fn("math.h", "double atan2(double y, double x)", "Arc tangent of y / x, using the signs to pick the quadrant."),
  fn("math.h", "double hypot(double x, double y)", "Square root of x² + y², without undue overflow."),
  fn("math.h", "double fmin(double x, double y)", "Smaller of two doubles."),
  fn("math.h", "double fmax(double x, double y)", "Larger of two doubles."),
  constant("math.h", "INFINITY", "Positive infinity (float)."),
  constant("math.h", "NAN", "A quiet not-a-number (float)."),
  constant("math.h", "HUGE_VAL", "Overflow result of double math functions."),
  // <ctype.h>
  fn("ctype.h", "int isalpha(int c)", "Non-zero for a letter."),
  fn("ctype.h", "int isdigit(int c)", "Non-zero for a decimal digit."),
  fn("ctype.h", "int isalnum(int c)", "Non-zero for a letter or a decimal digit."),
  fn("ctype.h", "int isspace(int c)", "Non-zero for whitespace: space, \\t, \\n, \\v, \\f or \\r."),
  fn("ctype.h", "int isupper(int c)", "Non-zero for an uppercase letter."),
  fn("ctype.h", "int islower(int c)", "Non-zero for a lowercase letter."),
  fn("ctype.h", "int ispunct(int c)", "Non-zero for a punctuation character."),
  fn("ctype.h", "int isxdigit(int c)", "Non-zero for a hexadecimal digit."),
  fn("ctype.h", "int toupper(int c)", "Uppercase form of a letter; other values unchanged."),
  fn("ctype.h", "int tolower(int c)", "Lowercase form of a letter; other values unchanged."),
  // <assert.h>
  macro("assert.h", "assert", "Aborts with a diagnostic when expression is zero, unless NDEBUG is defined.", "void assert(int expression)"),
  // <stdint.h>
  type("stdint.h", "int8_t", "Signed integer of exactly 8 bits."),
  type("stdint.h", "int16_t", "Signed integer of exactly 16 bits."),
  type("stdint.h", "int32_t", "Signed integer of exactly 32 bits."),
  type("stdint.h", "int64_t", "Signed integer of exactly 64 bits."),
  type("stdint.h", "uint8_t", "Unsigned integer of exactly 8 bits."),
  type("stdint.h", "uint16_t", "Unsigned integer of exactly 16 bits."),
  type("stdint.h", "uint32_t", "Unsigned integer of exactly 32 bits."),
  type("stdint.h", "uint64_t", "Unsigned integer of exactly 64 bits."),
  type("stdint.h", "intptr_t", "Signed integer able to hold a converted void pointer."),
  type("stdint.h", "uintptr_t", "Unsigned integer able to hold a converted void pointer."),
  type("stdint.h", "intmax_t", "Widest signed integer type."),
  constant("stdint.h", "INT32_MIN", "Minimum value of int32_t."),
  constant("stdint.h", "INT32_MAX", "Maximum value of int32_t."),
  constant("stdint.h", "UINT32_MAX", "Maximum value of uint32_t."),
  constant("stdint.h", "INT64_MIN", "Minimum value of int64_t."),
  constant("stdint.h", "INT64_MAX", "Maximum value of int64_t."),
  constant("stdint.h", "UINT64_MAX", "Maximum value of uint64_t."),
  constant("stdint.h", "SIZE_MAX", "Maximum value of size_t."),
  // <stddef.h>
  type(COMMON, "size_t", "Unsigned integer type of sizeof results and object sizes."),
  constant(COMMON, "NULL", "Null pointer constant."),
  type("stddef.h", "ptrdiff_t", "Signed integer type of the difference of two pointers."),
  macro("stddef.h", "offsetof", "Byte offset of a member within a struct type.", "size_t offsetof(type, member)"),
  // <stdbool.h>
  type("stdbool.h", "bool", "Boolean type (_Bool)."),
  constant("stdbool.h", "true", "Boolean true (1)."),
  constant("stdbool.h", "false", "Boolean false (0)."),
  // <limits.h>
  constant("limits.h", "CHAR_BIT", "Number of bits in a char."),
  constant("limits.h", "CHAR_MIN", "Minimum value of char."),
  constant("limits.h", "CHAR_MAX", "Maximum value of char."),
  constant("limits.h", "SHRT_MAX", "Maximum value of short."),
  constant("limits.h", "INT_MIN", "Minimum value of int."),
  constant("limits.h", "INT_MAX", "Maximum value of int."),
  constant("limits.h", "UINT_MAX", "Maximum value of unsigned int."),
  constant("limits.h", "LONG_MIN", "Minimum value of long."),
  constant("limits.h", "LONG_MAX", "Maximum value of long."),
  constant("limits.h", "ULONG_MAX", "Maximum value of unsigned long."),
  constant("limits.h", "LLONG_MIN", "Minimum value of long long."),
  constant("limits.h", "LLONG_MAX", "Maximum value of long long."),
  // <time.h>
  type("time.h", "time_t", "Arithmetic type of calendar time."),
  type("time.h", "clock_t", "Arithmetic type of processor time."),
  fn("time.h", "time_t time(time_t *timer)", "Current calendar time; also stored in *timer when timer is not NULL."),
  fn("time.h", "clock_t clock(void)", "Processor time used by the program, in CLOCKS_PER_SEC units."),
  fn("time.h", "double difftime(time_t end, time_t start)", "Difference end - start in seconds."),
  fn("time.h", "struct tm *localtime(const time_t *timer)", "Converts calendar time to broken-down local time."),
  fn("time.h", "time_t mktime(struct tm *timeptr)", "Converts broken-down local time to calendar time."),
  constant("time.h", "CLOCKS_PER_SEC", "Number of clock() ticks per second."),
  // <errno.h>
  macro("errno.h", "errno", "Error number set by library functions (int lvalue)."),
  constant("errno.h", "EDOM", "Error number: argument outside a math function's domain."),
  constant("errno.h", "ERANGE", "Error number: result out of range."),
  constant("errno.h", "EILSEQ", "Error number: illegal byte sequence."),
  // <float.h>
  constant("float.h", "FLT_MAX", "Maximum finite float."),
  constant("float.h", "FLT_MIN", "Minimum normalized positive float."),
  constant("float.h", "FLT_EPSILON", "Difference between 1 and the next float."),
  constant("float.h", "DBL_MAX", "Maximum finite double."),
  constant("float.h", "DBL_MIN", "Minimum normalized positive double."),
  constant("float.h", "DBL_EPSILON", "Difference between 1 and the next double."),
  // <inttypes.h>
  fn("inttypes.h", "intmax_t imaxabs(intmax_t j)", "Absolute value of an intmax_t."),
  constant("inttypes.h", "PRId32", "printf conversion for int32_t, e.g. \"%\" PRId32."),
  constant("inttypes.h", "PRIu32", "printf conversion for uint32_t."),
  constant("inttypes.h", "PRId64", "printf conversion for int64_t."),
  constant("inttypes.h", "PRIu64", "printf conversion for uint64_t."),
];

const BY_NAME: ReadonlyMap<string, LibcSymbol> = new Map(LIBC_SYMBOLS.map((s) => [s.name, s]));
const SIGNATURES = new Map<string, FunctionDecl | null>();

export function libcSymbol(name: string): LibcSymbol | undefined {
  return BY_NAME.get(name);
}

/** The parsed prototype of a function or function-like macro, memoized; null for other symbols. */
export function libcSignature(symbol: LibcSymbol): FunctionDecl | null {
  if (symbol.prototype === null) return null;
  const cached = SIGNATURES.get(symbol.name);
  if (cached !== undefined) return cached;
  const parsed = parsePrototype(symbol.prototype);
  SIGNATURES.set(symbol.name, parsed);
  return parsed;
}

/** True when one of the symbol's headers is `#include <…>`d. */
export function isIncluded(symbol: LibcSymbol, includes: readonly IncludeDirective[]): boolean {
  return includes.some((i) => i.system && symbol.headers.includes(i.header));
}
