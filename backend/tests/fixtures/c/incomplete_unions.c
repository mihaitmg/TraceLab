/* The only pointer to a block sits behind a pointer to a union never defined here, so no
   type tells that pointers may live there. The boxes come from an allocator no journal
   sees (looked up at run time), so no scan reads them either. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

union Opaque;
typedef union Opaque Alias;

int main(void) {
    void *(*quiet)(size_t) = (void *(*)(size_t))dlsym(RTLD_DEFAULT, "malloc");
#ifdef NAMED
    Alias *box = quiet(64);
#else
    union Opaque *box = quiet(64);
#endif
    char *text = strdup("kept");
    memcpy(box, &text, sizeof text);
    text = NULL;
    int steps = 0;
    steps++;
    steps++;
    memcpy(&text, box, sizeof text);
    return strcmp(text, "kept");
}
