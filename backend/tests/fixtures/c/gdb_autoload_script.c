/* Embeds a .debug_gdb_scripts inline Python script. GDB would run it when it loads the
 * binary if auto-load were allowed; the script writes the file $TRACELAB_TEST_MARKER
 * names. TraceLab starts GDB with auto-load off, so the marker must never appear. */
#include <stdio.h>

__asm__(
    ".pushsection \".debug_gdb_scripts\", \"MS\",%progbits,1\n"
    ".byte 4\n"
    ".ascii \"tracelab-autoload-probe\\n\"\n"
    ".ascii \"import os\\n\"\n"
    ".ascii \"path = os.environ.get('TRACELAB_TEST_MARKER')\\n\"\n"
    ".ascii \"if path:\\n\"\n"
    ".ascii \"    open(path, 'w').write('ran')\\n\"\n"
    ".byte 0\n"
    ".popsection\n");

int main(void) {
    int answer = 42;
    printf("%d\n", answer);
    return 0;
}
