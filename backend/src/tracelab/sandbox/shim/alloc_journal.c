/*
 * TraceLab allocator journal shim (journal ABI v3, see tracelab/heap/journal.py).
 *
 * Linked into trace binaries only, with -Wl,--wrap=<sym> for every symbol below. The
 * linker redirects only references made from the user's object file, so the user's
 * malloc/free/... calls (and &free taken in user code) land here, while libc's own
 * calls into its allocator go straight to glibc and are never journaled.
 *
 * Each wrapper appends one fixed 40-byte record to a MAP_SHARED file that the backend
 * created and presized; the backend reads it at every debugger stop. The wrappers
 * never allocate, never print and never extend the file. Built without debug info, so
 * the debugger steps over these frames; only the spill hook (alloc_journal_spill.c)
 * carries debug info, for the debugger to read its argument.
 */

#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <unistd.h>

#include "alloc_journal.h"

void *__real_malloc(size_t size);
void *__real_calloc(size_t nmemb, size_t size);
void *__real_realloc(void *ptr, size_t size);
void *__real_reallocarray(void *ptr, size_t nmemb, size_t size);
void __real_free(void *ptr);
void *__real_aligned_alloc(size_t alignment, size_t size);
int __real_posix_memalign(void **memptr, size_t alignment, size_t size);

/*
 * Weak: a program that defines one of these itself is linked without that --wrap
 * (tracelab/sandbox/alloc_shim.py), so nothing defines __real_<sym>. Its wrapper then has no
 * caller, and the unresolved reference must not fail the link.
 */
#define REAL_IF_WRAPPED __attribute__((weak))
REAL_IF_WRAPPED char *__real_strdup(const char *s);
REAL_IF_WRAPPED char *__real_strndup(const char *s, size_t n);
REAL_IF_WRAPPED ssize_t __real_getline(char **lineptr, size_t *n, FILE *stream);
REAL_IF_WRAPPED ssize_t __real_getdelim(char **lineptr, size_t *n, int delim, FILE *stream);
REAL_IF_WRAPPED int __real_vasprintf(char **strp, const char *fmt, va_list ap);
REAL_IF_WRAPPED char *__real_realpath(const char *path, char *resolved);

/*
 * The mapping's address is kept bit-inverted. The leak detector scans the program's
 * globals ([&__data_start, &_end), which includes this object's .bss) for words that
 * reference memory; a plain pointer to the journal mapping would look like a global
 * holding an unreadable container and make every leak check inconclusive. The
 * inverted word is a kernel-half value that never matches a user address.
 */
static uintptr_t journal_word;
static uint64_t capacity;
static int attach_done;
static int missed_before_attach;
static atomic_flag lock = ATOMIC_FLAG_INIT;
static __thread volatile sig_atomic_t depth;
static __thread struct journal_header *counted;

static struct journal_header *journal_get(void) {
    return journal_word != 0 ? (struct journal_header *)~journal_word : NULL;
}

static void journal_set(struct journal_header *hdr) {
    journal_word = hdr != NULL ? ~(uintptr_t)hdr : 0;
}

/* ------------------------------------------------------------------ locking */

static void lock_acquire(void) {
    unsigned spins = 0;
    while (atomic_flag_test_and_set_explicit(&lock, memory_order_acquire)) {
        if (++spins >= 64) {
            spins = 0;
            sched_yield();
        }
    }
}

static void lock_release(void) {
    atomic_flag_clear_explicit(&lock, memory_order_release);
}

/*
 * enter() returns 1 when this call may journal. A nested call on the same thread can
 * only come from a signal handler interrupting a wrapper: it skips journaling (and
 * the lock, which this thread may hold) and marks the journal incomplete.
 *
 * The outermost call also counts itself in the header's "inflight" word until it
 * returns, so a debugger stop that lands while a wrapper is mid-call (a signal handler,
 * a stdio cookie callback) knows the journal may lag the real heap.
 *
 * A signal may land between any two instructions, and its handler may allocate. While
 * "depth" is not 0 the handler's calls count as nested and leave "counted" alone, so depth
 * rises before anything else here and falls after everything else in leave(). The signal
 * fences keep the compiler from moving the lock or the count across those writes.
 */
static int enter(void) {
    struct journal_header *hdr = journal_get();
    int outermost = depth == 0;
    depth = depth + 1;
    atomic_signal_fence(memory_order_acq_rel);
    if (outermost) {
        if (hdr != NULL) {
            atomic_fetch_add_explicit(&hdr->inflight, 1, memory_order_relaxed);
            counted = hdr;
        }
        return 1;
    }
    if (hdr != NULL) {
        atomic_fetch_or_explicit(&hdr->lost, LOST_REENTRANT, memory_order_relaxed);
    }
    return 0;
}

static void leave(void) {
    if (depth == 1 && counted != NULL) {
        atomic_fetch_sub_explicit(&counted->inflight, 1, memory_order_release);
        counted = NULL;
    }
    atomic_signal_fence(memory_order_acq_rel);
    depth = depth - 1;
}

/* ------------------------------------------------------------------ writer */

static void journal_append(uint8_t kind, uint8_t flags, uintptr_t result, uintptr_t arg,
                           uint64_t size, uintptr_t caller) {
    struct journal_header *hdr = journal_get();
    if (hdr == NULL) {
        if (!attach_done) {
            missed_before_attach = 1;
        }
        return;
    }
    uint64_t slot = atomic_fetch_add_explicit(&hdr->reserved, 1, memory_order_relaxed);
    if (slot >= capacity) {
        atomic_fetch_or_explicit(&hdr->lost, LOST_OVERFLOW, memory_order_relaxed);
        return;
    }
    struct journal_record *rec = (struct journal_record *)(hdr + 1) + slot;
    rec->kind = kind;
    rec->flags = flags;
    rec->pad = 0;
    rec->result = (uint64_t)result;
    rec->arg = (uint64_t)arg;
    rec->size = size;
    rec->caller = (uint64_t)caller;
    atomic_store_explicit(&rec->commit, (uint32_t)(slot + 1), memory_order_release);
    if (slot + 1 >= capacity - capacity / 4) {
        /* Every other thread is halted while the debugger handles the hook (all-stop),
           so calling it under the journal lock cannot deadlock. */
        __tracelab_journal_spill(hdr);
    }
}

static uint64_t product_or_max(size_t a, size_t b) {
    size_t out;
    if (__builtin_mul_overflow(a, b, &out)) {
        return UINT64_MAX;
    }
    return (uint64_t)out;
}

static uint8_t failed_if(int failed) {
    return failed ? FLAG_FAILED : 0;
}

/* ------------------------------------------------------------------ attach */

static void detach_in_child(void) {
    atomic_flag_clear_explicit(&lock, memory_order_relaxed);
    counted = NULL;
    journal_set(NULL);
}

/*
 * The allocator calls of learn_tcache_key leave the key in their stack frames (glibc 2.39
 * does), where the program's uninitialised locals later read it: a random value would
 * make them differ on every run. This frame lies where theirs did: clearing it clears them.
 * It keeps no stack canary (-fstack-protector-strong is the distro default), which would
 * leave the process's random guard word in the cleared frame, and stays a real call.
 */
__attribute__((noinline, noipa, no_stack_protector)) static void clear_allocator_frames(void) {
    unsigned char frames[4096];
    explicit_bzero(frames, sizeof frames);
}

/*
 * glibc (>= 2.34) writes one random per-process word, its tcache key, into the second word
 * of every chunk it puts on a tcache bin. One chunk freed here shows it, so the backend can
 * tell a chunk freed out of sight from a live struct that only looks like one. The word is
 * cleared first: a glibc without the key (or with the tcache turned off) leaves it 0,
 * "unknown". The chunk is then taken back out of its bin and kept for the life of the
 * process (glibc >= 2.42 sets the tcache up only at the first free, after the chunk): the
 * program starts with the tcache set up and every bin empty, so its own blocks still sit
 * against the top chunk and grow in place. Through __real_* the probe is never journaled;
 * the address is kept as an integer so the compiler sees no read of freed memory.
 */
static void learn_tcache_key(struct journal_header *hdr) {
    volatile uint64_t *probe = __real_malloc(2 * sizeof(uint64_t));
    if (probe == NULL) {
        return;
    }
    uintptr_t at = (uintptr_t)probe;
    probe[1] = 0;
    __real_free((void *)probe);
    hdr->tcache_key = ((volatile uint64_t *)at)[1];
    (void)__real_malloc(2 * sizeof(uint64_t));
    clear_allocator_frames();
}

__attribute__((constructor(101))) static void journal_attach(void) {
    const char *path = getenv(JOURNAL_ENV);
    struct journal_header *hdr = NULL;
    int fd = -1;
    if (path == NULL || path[0] != '/') {
        goto done;
    }
    fd = open(path, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        goto done;
    }
    /* lseek, not fstat: a struct stat (inode, timestamps) left on the stack would show up,
       different on every run, in the program's uninitialised locals. */
    off_t size = lseek(fd, 0, SEEK_END);
    if (size < (off_t)sizeof(struct journal_header)) {
        goto done;
    }
    void *base = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (base == MAP_FAILED) {
        goto done;
    }
    hdr = base;
    uint64_t max_records =
        ((uint64_t)size - sizeof(struct journal_header)) / sizeof(struct journal_record);
    if (memcmp(hdr->magic, JOURNAL_MAGIC, 8) != 0 || hdr->version != JOURNAL_VERSION ||
        hdr->record_size != sizeof(struct journal_record) ||
        hdr->byte_order != BYTE_ORDER_MARK || hdr->capacity == 0 ||
        hdr->capacity > max_records) {
        munmap(base, (size_t)size);
        hdr = NULL;
        goto done;
    }
    capacity = hdr->capacity;
    hdr->pointer_size = (uint32_t)sizeof(void *);
    if (missed_before_attach) {
        atomic_fetch_or_explicit(&hdr->lost, LOST_BEFORE_ATTACH, memory_order_relaxed);
    }
    pthread_atfork(NULL, NULL, detach_in_child);
    learn_tcache_key(hdr); /* last: nothing allocates between the probe and the program */
    journal_set(hdr);
    atomic_store_explicit(&hdr->attached, 1, memory_order_release);
done:
    if (fd >= 0) {
        close(fd);
    }
    attach_done = 1;
}

/* ------------------------------------------------------------------ allocator */

__attribute__((noinline)) void *__wrap_malloc(size_t size) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        void *p = __real_malloc(size);
        leave();
        return p;
    }
    lock_acquire();
    void *p = __real_malloc(size);
    journal_append(EV_MALLOC, failed_if(p == NULL && size != 0), (uintptr_t)p, 0, size,
                   caller);
    lock_release();
    leave();
    return p;
}

__attribute__((noinline)) void *__wrap_calloc(size_t nmemb, size_t size) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        void *p = __real_calloc(nmemb, size);
        leave();
        return p;
    }
    uint64_t total = product_or_max(nmemb, size);
    lock_acquire();
    void *p = __real_calloc(nmemb, size);
    journal_append(EV_CALLOC, failed_if(p == NULL && total != 0), (uintptr_t)p, 0, total,
                   caller);
    lock_release();
    leave();
    return p;
}

/*
 * realloc and reallocarray hold the lock across the real call: the old block may be
 * released inside it, and another thread's allocation that reuses the address must
 * be journaled after this record. "failed" means the old block is still live.
 */
static void *reallocate(uint8_t kind, void *ptr, size_t nmemb, size_t size, uintptr_t caller) {
    uint64_t total = kind == EV_REALLOC ? (uint64_t)size : product_or_max(nmemb, size);
    if (!enter()) {
        void *p = kind == EV_REALLOC ? __real_realloc(ptr, size)
                                     : __real_reallocarray(ptr, nmemb, size);
        leave();
        return p;
    }
    lock_acquire();
    void *p = kind == EV_REALLOC ? __real_realloc(ptr, size)
                                 : __real_reallocarray(ptr, nmemb, size);
    /* realloc(p, 0) with p != NULL frees p and may return NULL: not a failure. */
    int failed = p == NULL && !(ptr != NULL && total == 0);
    journal_append(kind, failed_if(failed), (uintptr_t)p, (uintptr_t)ptr, total, caller);
    lock_release();
    leave();
    return p;
}

__attribute__((noinline)) void *__wrap_realloc(void *ptr, size_t size) {
    return reallocate(EV_REALLOC, ptr, 1, size, (uintptr_t)__builtin_return_address(0));
}

__attribute__((noinline)) void *__wrap_reallocarray(void *ptr, size_t nmemb, size_t size) {
    return reallocate(EV_REALLOCARRAY, ptr, nmemb, size,
                      (uintptr_t)__builtin_return_address(0));
}

/* The free is journaled before the block goes back to the allocator. */
__attribute__((noinline)) void __wrap_free(void *ptr) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        __real_free(ptr);
        leave();
        return;
    }
    lock_acquire();
    journal_append(EV_FREE, 0, 0, (uintptr_t)ptr, 0, caller);
    __real_free(ptr);
    lock_release();
    leave();
}

__attribute__((noinline)) void *__wrap_aligned_alloc(size_t alignment, size_t size) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        void *p = __real_aligned_alloc(alignment, size);
        leave();
        return p;
    }
    lock_acquire();
    void *p = __real_aligned_alloc(alignment, size);
    journal_append(EV_ALIGNED, failed_if(p == NULL), (uintptr_t)p, 0, size, caller);
    lock_release();
    leave();
    return p;
}

__attribute__((noinline)) int __wrap_posix_memalign(void **memptr, size_t alignment,
                                                    size_t size) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        int rc = __real_posix_memalign(memptr, alignment, size);
        leave();
        return rc;
    }
    lock_acquire();
    int rc = __real_posix_memalign(memptr, alignment, size);
    uintptr_t p = rc == 0 ? (uintptr_t)*memptr : 0;
    journal_append(EV_ALIGNED, failed_if(rc != 0), p, 0, size, caller);
    lock_release();
    leave();
    return rc;
}

/* ------------------------------------------------------------------ ownership transfer */

/* Blocks allocated by libc on the caller's behalf, with the size their contract defines. */
static void journal_fresh(uint8_t kind, const char *p, uint64_t size, uintptr_t caller) {
    lock_acquire();
    journal_append(kind, failed_if(p == NULL), (uintptr_t)p, 0, p == NULL ? 0 : size, caller);
    lock_release();
}

__attribute__((noinline)) char *__wrap_strdup(const char *s) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        char *p = __real_strdup(s);
        leave();
        return p;
    }
    char *p = __real_strdup(s);
    journal_fresh(EV_STRDUP, p, p == NULL ? 0 : strlen(p) + 1, caller);
    leave();
    return p;
}

__attribute__((noinline)) char *__wrap_strndup(const char *s, size_t n) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (!enter()) {
        char *p = __real_strndup(s, n);
        leave();
        return p;
    }
    char *p = __real_strndup(s, n);
    journal_fresh(EV_STRNDUP, p, p == NULL ? 0 : strlen(p) + 1, caller);
    leave();
    return p;
}

__attribute__((noinline)) char *__wrap_realpath(const char *path, char *resolved) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    if (resolved != NULL || !enter()) {
        char *p = __real_realpath(path, resolved);
        if (resolved == NULL) {
            leave();
        }
        return p;
    }
    char *p = __real_realpath(path, NULL);
    if (p != NULL) {
        journal_fresh(EV_REALPATH, p, strlen(p) + 1, caller);
    }
    leave();
    return p;
}

static int format_owned(char **strp, const char *fmt, va_list ap, uintptr_t caller) {
    if (!enter()) {
        int rc = __real_vasprintf(strp, fmt, ap);
        leave();
        return rc;
    }
    int rc = __real_vasprintf(strp, fmt, ap);
    if (rc >= 0) {
        journal_fresh(EV_ASPRINTF, *strp, (uint64_t)rc + 1, caller);
    }
    leave();
    return rc;
}

__attribute__((noinline)) int __wrap_vasprintf(char **strp, const char *fmt, va_list ap) {
    return format_owned(strp, fmt, ap, (uintptr_t)__builtin_return_address(0));
}

__attribute__((noinline)) int __wrap_asprintf(char **strp, const char *fmt, ...) {
    uintptr_t caller = (uintptr_t)__builtin_return_address(0);
    va_list ap;
    va_start(ap, fmt);
    int rc = format_owned(strp, fmt, ap, caller);
    va_end(ap);
    return rc;
}

/*
 * getline/getdelim may block on input, so the lock is not held across the real call
 * (a deadlock would be worse than a reordered record: the replay's "allocator returned
 * a live address" backstop turns such a reorder into an inexact ledger, never a false
 * verdict). A changed buffer or size is journaled as a realloc with the new *n, the
 * exact size glibc passed to malloc/realloc. *n means nothing while *lineptr is NULL (the
 * program may leave it unset), so it is read only beside a buffer.
 */
static ssize_t read_delimited(char **lineptr, size_t *n, int delim, FILE *stream, int is_line,
                              uintptr_t caller) {
    if (!enter()) {
        ssize_t rc = is_line ? __real_getline(lineptr, n, stream)
                             : __real_getdelim(lineptr, n, delim, stream);
        leave();
        return rc;
    }
    char *before = lineptr != NULL ? *lineptr : NULL;
    size_t before_n = before != NULL && n != NULL ? *n : 0;
    ssize_t rc = is_line ? __real_getline(lineptr, n, stream)
                         : __real_getdelim(lineptr, n, delim, stream);
    if (lineptr != NULL && n != NULL && *lineptr != NULL &&
        (*lineptr != before || *n != before_n)) {
        lock_acquire();
        journal_append(EV_GETDELIM, 0, (uintptr_t)*lineptr, (uintptr_t)before, *n, caller);
        lock_release();
    }
    leave();
    return rc;
}

__attribute__((noinline)) ssize_t __wrap_getline(char **lineptr, size_t *n, FILE *stream) {
    return read_delimited(lineptr, n, '\n', stream, 1, (uintptr_t)__builtin_return_address(0));
}

__attribute__((noinline)) ssize_t __wrap_getdelim(char **lineptr, size_t *n, int delim,
                                                  FILE *stream) {
    return read_delimited(lineptr, n, delim, stream, 0,
                          (uintptr_t)__builtin_return_address(0));
}
