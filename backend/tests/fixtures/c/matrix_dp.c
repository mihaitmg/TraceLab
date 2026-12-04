#include <stdio.h>

int main(void) {
    int dp[4][5];
    for (int i = 0; i < 4; i++) {
        for (int j = 0; j < 5; j++) {
            if (i == 0 || j == 0)
                dp[i][j] = 1;
            else
                dp[i][j] = dp[i - 1][j] + dp[i][j - 1];
        }
    }
    printf("paths=%d\n", dp[3][4]);
    return 0;
}
