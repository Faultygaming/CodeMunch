/* Fixed-size ring buffer for byte streams. */
#include <stddef.h>
#include "ringbuf.h"

#define RING_CAP 64
#define RING_MASK(n) ((n) & (RING_CAP - 1))

/* One buffer; head and tail wrap at RING_CAP. */
typedef struct ring {
    unsigned char data[RING_CAP];
    size_t head;
    size_t tail;
} ring_t;

struct stats {
    unsigned long pushed;
};

enum ring_state { RING_EMPTY, RING_FULL };

typedef int (*ring_visit_fn)(unsigned char byte, void *ctx);

static const int ring_version = 2;
static int ring_debug = 0;
int (*ring_hook)(int);

size_t ring_len(const ring_t *r);
char **ring_names(void);

// Push one byte; returns 0 when full.
int ring_push(ring_t *r, unsigned char b)
{
    if (r->head - r->tail == RING_CAP)
        return 0;
    r->data[RING_MASK(r->head++)] = b;
    return 1;
}

size_t ring_len(const ring_t *r)
{
    return r->head - r->tail;
}

#ifdef RING_TRACE
static void ring_log(const char *msg) { (void)msg; }
#else
static void ring_log(const char *msg) { }
#endif

int (*ring_pick(int which))(int)
{
    return which ? ring_hook : NULL;
}
