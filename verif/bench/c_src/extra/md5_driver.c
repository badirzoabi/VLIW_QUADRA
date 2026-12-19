/* QUADRA's own driver plumbing around the real md5() function
 * (md5_core.c) -- a trivial bump allocator standing in for Embench's
 * own BEEBS heap, and a bench() entry point matching this project's
 * "0 = pass" convention. h0/h1/h2/h3 (md5_core.c, non-static) are read
 * back directly by their own symbol addresses -- no separate result
 * store needed. */
#include <stdint.h>
#include <stddef.h>

#define MSG_SIZE 1000
#define HEAP_SIZE 1200

static char heap[HEAP_SIZE];
static unsigned int heap_top = 0;

void *calloc_beebs(unsigned int nmemb, unsigned int size) {
    unsigned int total = nmemb * size;
    unsigned int i;
    char *p = &heap[heap_top];
    heap_top += total;
    for (i = 0; i < total; i++) p[i] = 0;
    return p;
}

void free_beebs(void *p) {
    (void)p;
}

void md5(uint8_t *initial_msg, size_t initial_len);

int bench(void) {
    uint8_t msg[MSG_SIZE];
    int i;
    for (i = 0; i < MSG_SIZE; i++) msg[i] = (uint8_t)i;

    md5(msg, MSG_SIZE);

    return 0;
}
