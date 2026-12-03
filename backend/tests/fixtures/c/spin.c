void spin(void) {
    volatile unsigned long ticks = 0;
    for (;;)
        ticks++;
}

int main(void) {
    int ready = 1;
    spin();
    return ready;
}
