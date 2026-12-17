/*
 * TraceLab allocator journal ABI v3, shared by the shim's two translation units
 * (see tracelab/heap/journal.py for the reader's view of the same layout).
 */
#ifndef TRACELAB_ALLOC_JOURNAL_H
#define TRACELAB_ALLOC_JOURNAL_H

#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>

#define JOURNAL_ENV "TRACELAB_ALLOC_JOURNAL"
#define JOURNAL_MAGIC "TLJRNL1\0" /* the format family; JOURNAL_VERSION tells the ABI */
#define JOURNAL_VERSION 3u
#define BYTE_ORDER_MARK 0x01020304u

enum event_kind {
    EV_MALLOC = 1,
    EV_CALLOC = 2,
    EV_REALLOC = 3,
    EV_REALLOCARRAY = 4,
    EV_FREE = 5,
    EV_STRDUP = 6,
    EV_STRNDUP = 7,
    EV_GETDELIM = 8,
    EV_ASPRINTF = 9,
    EV_REALPATH = 10,
    EV_ALIGNED = 11,
};

enum lost_flag {
    LOST_OVERFLOW = 1u,
    LOST_REENTRANT = 2u,
    LOST_BEFORE_ATTACH = 4u,
};

#define FLAG_FAILED 1u

struct journal_header {
    char magic[8];
    uint32_t version;
    uint32_t record_size;
    uint64_t capacity;
    _Atomic uint64_t reserved;
    _Atomic uint32_t lost;
    _Atomic uint32_t attached;
    uint32_t byte_order;
    uint32_t pointer_size;
    _Atomic uint32_t inflight;
    uint32_t laps;
    uint64_t tcache_key; /* glibc's tcache key, learned at attach (0: unknown) */
};

struct journal_record {
    _Atomic uint32_t commit;
    uint8_t kind;
    uint8_t flags;
    uint16_t pad;
    uint64_t result;
    uint64_t arg;
    uint64_t size;
    uint64_t caller;
};

_Static_assert(sizeof(struct journal_header) == 64, "journal header is 64 bytes");
_Static_assert(offsetof(struct journal_header, reserved) == 24, "reserved at 24");
_Static_assert(offsetof(struct journal_header, lost) == 32, "lost at 32");
_Static_assert(offsetof(struct journal_header, attached) == 36, "attached at 36");
_Static_assert(offsetof(struct journal_header, byte_order) == 40, "byte_order at 40");
_Static_assert(offsetof(struct journal_header, inflight) == 48, "inflight at 48");
_Static_assert(offsetof(struct journal_header, laps) == 52, "laps at 52");
_Static_assert(offsetof(struct journal_header, tcache_key) == 56, "tcache_key at 56");
_Static_assert(sizeof(struct journal_record) == 40, "journal record is 40 bytes");
_Static_assert(offsetof(struct journal_record, result) == 8, "result at 8");
_Static_assert(offsetof(struct journal_record, caller) == 32, "caller at 32");
_Static_assert(sizeof(_Atomic uint64_t) == 8, "64-bit atomics are plain words");

/*
 * Called after a record is committed once the journal is three quarters full. The
 * debugger's GDB extension keeps an internal breakpoint here that never stops the
 * program: when every reserved record is committed it copies them out, clears them
 * and "reserved", and counts one more lap in "laps". Without a debugger it does
 * nothing and the journal overflows as in v1 (LOST_OVERFLOW).
 */
void __tracelab_journal_spill(struct journal_header *hdr);

#endif
