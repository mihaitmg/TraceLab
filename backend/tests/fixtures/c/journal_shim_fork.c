#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    char *kept = malloc(32);
    pid_t child = fork();
    if (child == 0) {
        for (int i = 0; i < 5; i++) {
            char *p = malloc(64);
            p[0] = 1;
        }
        _exit(0);
    }
    int status = 0;
    waitpid(child, &status, 0);
    kept[0] = 1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
