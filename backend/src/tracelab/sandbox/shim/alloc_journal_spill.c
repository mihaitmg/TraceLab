/*
 * The journal spill hook, alone in this translation unit so that it alone carries
 * debug info (-g): the GDB extension reads its "hdr" argument by name, the same on
 * every architecture. It does nothing itself; see alloc_journal.h.
 */

#include "alloc_journal.h"

__attribute__((noinline, noipa, used)) void
__tracelab_journal_spill(struct journal_header *hdr) {
    /* Keep the call and its argument: the debugger's breakpoint is the whole point. */
    __asm__ volatile("" : : "r"(hdr) : "memory");
}
