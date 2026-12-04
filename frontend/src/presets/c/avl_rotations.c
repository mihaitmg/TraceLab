/* AVL tree: every insertion rebalances with single or double rotations. */
#include <stdio.h>
#include <stdlib.h>

typedef struct AVLNode {
    int key;
    int height;
    struct AVLNode *left;
    struct AVLNode *right;
} AVLNode;

int height(AVLNode *n) {
    return n ? n->height : 0;
}

int max(int a, int b) {
    return a > b ? a : b;
}

AVLNode *new_node(int key) {
    AVLNode *node = malloc(sizeof(AVLNode));
    node->key = key;
    node->height = 1;
    node->left = NULL;
    node->right = NULL;
    return node;
}

AVLNode *rotate_right(AVLNode *y) {
    AVLNode *x = y->left;
    AVLNode *T2 = x->right;
    x->right = y;
    y->left = T2;
    y->height = max(height(y->left), height(y->right)) + 1;
    x->height = max(height(x->left), height(x->right)) + 1;
    return x;
}

AVLNode *rotate_left(AVLNode *x) {
    AVLNode *y = x->right;
    AVLNode *T2 = y->left;
    y->left = x;
    x->right = T2;
    x->height = max(height(x->left), height(x->right)) + 1;
    y->height = max(height(y->left), height(y->right)) + 1;
    return y;
}

AVLNode *insert(AVLNode *node, int key) {
    if (node == NULL)
        return new_node(key);
    if (key < node->key)
        node->left = insert(node->left, key);
    else if (key > node->key)
        node->right = insert(node->right, key);
    else
        return node;

    node->height = 1 + max(height(node->left), height(node->right));
    int balance = height(node->left) - height(node->right);

    if (balance > 1 && key < node->left->key)
        return rotate_right(node);                /* left-left */
    if (balance < -1 && key > node->right->key)
        return rotate_left(node);                 /* right-right */
    if (balance > 1 && key > node->left->key) {   /* left-right */
        node->left = rotate_left(node->left);
        return rotate_right(node);
    }
    if (balance < -1 && key < node->right->key) { /* right-left */
        node->right = rotate_right(node->right);
        return rotate_left(node);
    }
    return node;
}

void free_tree(AVLNode *node) {
    if (node == NULL)
        return;
    free_tree(node->left);
    free_tree(node->right);
    free(node);
}

int main(void) {
    int keys[9] = {30, 20, 10, 40, 50, 25, 22, 5, 4};
    AVLNode *root = NULL;
    for (int i = 0; i < 9; i++)
        root = insert(root, keys[i]);
    printf("root=%d height=%d\n", root->key, root->height);
    free_tree(root);
    return 0;
}
