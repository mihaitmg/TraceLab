/**
 * `<stdio.h>`: the ISO C stream API plus the POSIX extensions glibc declares by default
 * (`getline`, `getdelim`, `dprintf`, `asprintf`). `gets` (removed in C11) and `tmpnam`
 * (unsafe) are left out.
 */

import { constant, fn, type LibcSymbol, macro, type } from "./libcEntry";

export const LIBC_IO: readonly LibcSymbol[] = [
  type("stdio.h", "FILE", "Opaque type of a stream."),
  type("stdio.h", "fpos_t", "Opaque file position, saved by fgetpos and restored by fsetpos."),
  type("stdio.h", "ssize_t", "Signed counterpart of size_t (POSIX); getline returns -1 as ssize_t on failure."),
  constant("stdio.h", "EOF", "Negative int returned at end of input or on error."),
  constant("stdio.h", "BUFSIZ", "Size of the buffer setbuf expects."),
  constant("stdio.h", "FOPEN_MAX", "Minimum number of streams that can be open at once."),
  constant("stdio.h", "FILENAME_MAX", "Size of a char array long enough for the longest file name."),
  constant("stdio.h", "SEEK_SET", "fseek origin: the beginning of the file."),
  constant("stdio.h", "SEEK_CUR", "fseek origin: the current position."),
  constant("stdio.h", "SEEK_END", "fseek origin: the end of the file."),
  macro("stdio.h", "stdin", "Standard input stream (FILE *)."),
  macro("stdio.h", "stdout", "Standard output stream (FILE *)."),
  macro("stdio.h", "stderr", "Standard error stream (FILE *)."),
  // Operations on files
  fn("stdio.h", "int remove(const char *filename)", "Deletes a file; 0 on success."),
  fn("stdio.h", "int rename(const char *oldpath, const char *newpath)", "Renames a file, replacing newpath if it exists; 0 on success."),
  fn("stdio.h", "FILE *tmpfile(void)", "Opens a temporary binary file, deleted when closed; NULL on failure."),
  // File access
  fn("stdio.h", "FILE *fopen(const char *filename, const char *mode)", "Opens a file; NULL on failure."),
  fn("stdio.h", "FILE *freopen(const char *filename, const char *mode, FILE *stream)", "Reopens stream on another file or mode, e.g. to redirect stdin; NULL on failure."),
  fn("stdio.h", "int fclose(FILE *stream)", "Flushes and closes a stream; 0 on success, EOF on error."),
  fn("stdio.h", "int fflush(FILE *stream)", "Writes out buffered output of a stream; fflush(NULL) flushes all output streams."),
  fn("stdio.h", "void setbuf(FILE *stream, char *buf)", "Gives a stream a BUFSIZ-byte buffer; NULL makes it unbuffered."),
  fn("stdio.h", "int setvbuf(FILE *stream, char *buf, int mode, size_t size)", "Sets a stream's buffering mode (_IOFBF, _IOLBF or _IONBF) and buffer."),
  // Formatted output
  fn("stdio.h", "int printf(const char *format, ...)", "Writes formatted output to stdout."),
  fn("stdio.h", "int fprintf(FILE *stream, const char *format, ...)", "Writes formatted output to a stream."),
  fn("stdio.h", "int dprintf(int fd, const char *format, ...)", "Writes formatted output to a file descriptor (POSIX)."),
  fn("stdio.h", "int sprintf(char *str, const char *format, ...)", "Writes formatted output to a buffer, without a size limit."),
  fn("stdio.h", "int snprintf(char *str, size_t size, const char *format, ...)", "Writes at most size bytes, NUL included; returns the untruncated length."),
  fn("stdio.h", "int asprintf(char **strp, const char *fmt, ...)", "Prints into a new malloc'd string stored in *strp; free it after use (GNU)."),
  fn("stdio.h", "int vprintf(const char *format, va_list ap)", "printf with the arguments taken from a va_list."),
  fn("stdio.h", "int vfprintf(FILE *stream, const char *format, va_list ap)", "fprintf with the arguments taken from a va_list."),
  fn("stdio.h", "int vsprintf(char *str, const char *format, va_list ap)", "sprintf with the arguments taken from a va_list."),
  fn("stdio.h", "int vsnprintf(char *str, size_t size, const char *format, va_list ap)", "snprintf with the arguments taken from a va_list."),
  // Formatted input
  fn("stdio.h", "int scanf(const char *format, ...)", "Reads formatted input from stdin; returns the number of items assigned."),
  fn("stdio.h", "int fscanf(FILE *stream, const char *format, ...)", "Reads formatted input from a stream."),
  fn("stdio.h", "int sscanf(const char *str, const char *format, ...)", "Reads formatted input from a string."),
  fn("stdio.h", "int vscanf(const char *format, va_list ap)", "scanf with the arguments taken from a va_list."),
  fn("stdio.h", "int vfscanf(FILE *stream, const char *format, va_list ap)", "fscanf with the arguments taken from a va_list."),
  fn("stdio.h", "int vsscanf(const char *str, const char *format, va_list ap)", "sscanf with the arguments taken from a va_list."),
  // Character input and output
  fn("stdio.h", "int fgetc(FILE *stream)", "Reads one character from a stream; EOF at end of input."),
  fn("stdio.h", "int getc(FILE *stream)", "Like fgetc, but may be a macro that evaluates stream more than once."),
  fn("stdio.h", "int getchar(void)", "Reads one character from stdin; EOF at end of input."),
  fn("stdio.h", "char *fgets(char *str, int n, FILE *stream)", "Reads at most n - 1 characters of one line into str; NULL at end of input."),
  fn("stdio.h", "ssize_t getline(char **lineptr, size_t *n, FILE *stream)", "Reads a whole line into *lineptr, growing it with realloc; -1 at end of input (POSIX)."),
  fn("stdio.h", "ssize_t getdelim(char **lineptr, size_t *n, int delim, FILE *stream)", "Like getline, but reads up to delim instead of a newline (POSIX)."),
  fn("stdio.h", "int ungetc(int c, FILE *stream)", "Pushes c back onto a stream so the next read returns it."),
  fn("stdio.h", "int fputc(int c, FILE *stream)", "Writes one character to a stream."),
  fn("stdio.h", "int putc(int c, FILE *stream)", "Like fputc, but may be a macro that evaluates stream more than once."),
  fn("stdio.h", "int putchar(int c)", "Writes one character to stdout."),
  fn("stdio.h", "int fputs(const char *s, FILE *stream)", "Writes a string to a stream, without a newline."),
  fn("stdio.h", "int puts(const char *s)", "Writes a string and a newline to stdout."),
  // Direct input and output
  fn("stdio.h", "size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream)", "Reads up to nmemb objects of size bytes from a stream."),
  fn("stdio.h", "size_t fwrite(const void *ptr, size_t size, size_t nmemb, FILE *stream)", "Writes nmemb objects of size bytes to a stream."),
  // File positioning
  fn("stdio.h", "int fseek(FILE *stream, long offset, int whence)", "Moves the file position to offset from SEEK_SET, SEEK_CUR or SEEK_END; 0 on success."),
  fn("stdio.h", "long ftell(FILE *stream)", "Current file position of a stream; -1L on error."),
  fn("stdio.h", "void rewind(FILE *stream)", "Moves the file position to the start and clears the error indicator."),
  fn("stdio.h", "int fgetpos(FILE *stream, fpos_t *pos)", "Stores the current file position in *pos; 0 on success."),
  fn("stdio.h", "int fsetpos(FILE *stream, const fpos_t *pos)", "Restores a file position saved by fgetpos; 0 on success."),
  // Error handling
  fn("stdio.h", "int feof(FILE *stream)", "Non-zero when the end-of-file indicator of a stream is set."),
  fn("stdio.h", "int ferror(FILE *stream)", "Non-zero when the error indicator of a stream is set."),
  fn("stdio.h", "void clearerr(FILE *stream)", "Clears the end-of-file and error indicators of a stream."),
  fn("stdio.h", "void perror(const char *s)", "Writes s and the message for errno to stderr."),
];
