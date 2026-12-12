/* Never terminates: the profile must be cut by the wall-clock timeout. */
volatile unsigned long counter;

static void spin(void) {
    for (;;)
        counter++;
}

int main(void) {
    spin();
    return 0;
}
