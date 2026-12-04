/* Minimum path sum DP: dp starts at ∞ (INT_MAX) and fills row by row. */
#include <limits.h>
#include <stdio.h>

int min(int a, int b) {
    return a < b ? a : b;
}

int main(void) {
    int cost[4][5] = {
        {1, 3, 1, 2, 8},
        {1, 5, 1, 9, 1},
        {4, 2, 1, 3, 2},
        {7, 1, 6, 1, 1},
    };
    int dp[4][5];
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 5; j++)
            dp[i][j] = INT_MAX;

    for (int i = 0; i < 4; i++) {
        for (int j = 0; j < 5; j++) {
            if (i == 0 && j == 0)
                dp[i][j] = cost[i][j];
            else if (i == 0)
                dp[i][j] = dp[i][j - 1] + cost[i][j];
            else if (j == 0)
                dp[i][j] = dp[i - 1][j] + cost[i][j];
            else
                dp[i][j] = min(dp[i - 1][j], dp[i][j - 1]) + cost[i][j];
        }
    }
    printf("min path sum=%d\n", dp[3][4]);
    return 0;
}
