#include <math.h>
#include <stdio.h>

double polar_angle(double x, double y) {
    double angle = atan2(y, x);
    return angle;
}

int main(void) {
    double total = 0.0;
    for (int i = 1; i <= 4; i++) {
        double side = sqrt(i);
        total += polar_angle(side, 1.0) + pow(side, 2.0);
    }
    printf("total=%.4f\n", total);
    return 0;
}
