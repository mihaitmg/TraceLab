/**
 * `<string.h>` (ISO C plus the POSIX `strdup`, `strndup`, `strnlen` and `strtok_r`),
 * `<strings.h>` (POSIX) and `<ctype.h>`.
 */

import { fn, type LibcSymbol } from "./libcEntry";

export const LIBC_STRING: readonly LibcSymbol[] = [
  // <string.h>: copying
  fn("string.h", "void *memcpy(void *dest, const void *src, size_t n)", "Copies n bytes; the regions must not overlap."),
  fn("string.h", "void *memmove(void *dest, const void *src, size_t n)", "Copies n bytes; the regions may overlap."),
  fn("string.h", "char *strcpy(char *dest, const char *src)", "Copies a string, terminating NUL included; dest must be large enough."),
  fn("string.h", "char *strncpy(char *dest, const char *src, size_t n)", "Copies at most n characters; dest is not NUL-terminated if src is longer."),
  fn("string.h", "char *strdup(const char *s)", "Copies a string into new malloc'd memory; free it after use (POSIX)."),
  fn("string.h", "char *strndup(const char *s, size_t n)", "Copies at most n characters into new malloc'd memory, adding a NUL (POSIX)."),
  // concatenation
  fn("string.h", "char *strcat(char *dest, const char *src)", "Appends src to dest."),
  fn("string.h", "char *strncat(char *dest, const char *src, size_t n)", "Appends at most n characters of src to dest, then a NUL."),
  // comparison
  fn("string.h", "int memcmp(const void *s1, const void *s2, size_t n)", "Compares n bytes; <0, 0 or >0."),
  fn("string.h", "int strcmp(const char *s1, const char *s2)", "Compares two strings; <0, 0 or >0."),
  fn("string.h", "int strncmp(const char *s1, const char *s2, size_t n)", "Compares at most n characters of two strings."),
  fn("string.h", "int strcoll(const char *s1, const char *s2)", "Compares two strings in the collation order of the current locale."),
  fn("string.h", "size_t strxfrm(char *dest, const char *src, size_t n)", "Transforms src so that strcmp on results orders as strcoll; returns the full length."),
  // search
  fn("string.h", "void *memchr(const void *s, int c, size_t n)", "First byte c in the first n bytes; NULL when absent."),
  fn("string.h", "char *strchr(const char *s, int c)", "First occurrence of c in a string; NULL when absent."),
  fn("string.h", "char *strrchr(const char *s, int c)", "Last occurrence of c in a string; NULL when absent."),
  fn("string.h", "char *strstr(const char *haystack, const char *needle)", "First occurrence of needle in haystack; NULL when absent."),
  fn("string.h", "char *strpbrk(const char *s, const char *accept)", "First character of s that occurs in accept; NULL when none does."),
  fn("string.h", "size_t strspn(const char *s, const char *accept)", "Length of the leading part of s made only of characters in accept."),
  fn("string.h", "size_t strcspn(const char *s, const char *reject)", "Length of the leading part of s made of characters not in reject."),
  fn("string.h", "char *strtok(char *str, const char *delim)", "Splits a string into tokens, modifying it; NULL when done."),
  fn("string.h", "char *strtok_r(char *str, const char *delim, char **saveptr)", "Reentrant strtok that keeps its position in *saveptr (POSIX)."),
  // miscellaneous
  fn("string.h", "void *memset(void *dest, int c, size_t n)", "Fills n bytes with the byte value c."),
  fn("string.h", "char *strerror(int errnum)", "Message text for an error number."),
  fn("string.h", "size_t strlen(const char *s)", "Length of a string, without the terminating NUL."),
  fn("string.h", "size_t strnlen(const char *s, size_t maxlen)", "Length of a string, but at most maxlen (POSIX)."),
  // <strings.h>
  fn("strings.h", "int strcasecmp(const char *s1, const char *s2)", "Compares two strings ignoring case; <0, 0 or >0 (POSIX)."),
  fn("strings.h", "int strncasecmp(const char *s1, const char *s2, size_t n)", "Compares at most n characters of two strings ignoring case (POSIX)."),
  fn("strings.h", "int ffs(int i)", "Position of the least significant set bit, counting from 1; 0 when i is 0 (POSIX)."),
  // <ctype.h>: c must be EOF or representable as unsigned char
  fn("ctype.h", "int isalnum(int c)", "Non-zero for a letter or a decimal digit."),
  fn("ctype.h", "int isalpha(int c)", "Non-zero for a letter."),
  fn("ctype.h", "int isblank(int c)", "Non-zero for a space or a horizontal tab."),
  fn("ctype.h", "int iscntrl(int c)", "Non-zero for a control character."),
  fn("ctype.h", "int isdigit(int c)", "Non-zero for a decimal digit."),
  fn("ctype.h", "int isgraph(int c)", "Non-zero for a printable character other than space."),
  fn("ctype.h", "int islower(int c)", "Non-zero for a lowercase letter."),
  fn("ctype.h", "int isprint(int c)", "Non-zero for a printable character, space included."),
  fn("ctype.h", "int ispunct(int c)", "Non-zero for a printable character that is not a space, letter or digit."),
  fn("ctype.h", "int isspace(int c)", "Non-zero for whitespace: space, \\t, \\n, \\v, \\f or \\r."),
  fn("ctype.h", "int isupper(int c)", "Non-zero for an uppercase letter."),
  fn("ctype.h", "int isxdigit(int c)", "Non-zero for a hexadecimal digit."),
  fn("ctype.h", "int tolower(int c)", "Lowercase form of a letter; other values unchanged."),
  fn("ctype.h", "int toupper(int c)", "Uppercase form of a letter; other values unchanged."),
];
