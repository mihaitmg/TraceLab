/* long double values no double can hold: they must reach the wire as text, never null. */
int main(void) {
    long double wide[3] = {1e400L, -1e400L, 2.5L};
    long double one = wide[0];
    return one < wide[1];
}
