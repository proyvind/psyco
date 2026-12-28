/* Bounded trace for a dictionary or a collection of dictionaries sharing
 * ordered keys. Learn only after CPython has produced the exact same frame.
 * A plan owns a few exact key strings, never a record or its scalar values. */
#include <sys/mman.h>
#include <emmintrin.h>
#include "../ivm/asm-fragment.h"

#define RECORD_SPILL 14
#define ROWS 64
#define KEYS 16
#define SLOTS 256
#define FRAME 4096
#define SCALAR_WRITE_SLOTS 8
#define SCALAR_WRITE_WARMUP 8
typedef void (*Transfer)(const void *, void *);
typedef struct {
    int list, collection, count, unique, fields, slots, size, protocol;
    unsigned char row[ROWS], kind[SLOTS];
    uint16_t offset[SLOTS];
    PyObject *outer[KEYS], *keys[KEYS];
    unsigned char bytes[FRAME], mask[FRAME];
    Transfer write;
    void *page;
    size_t length;
    int nullable, write_failed, scalar_writes;
} Graph;
typedef struct {
    /* Keep the previous successful plan per root type. Alternating
     * shapes then reuse both code pages instead of compiling on misses.
     * Hits never reorder entries or transfer ownership. */
    Graph *plans[2], *previous[2];
    /* A small FIFO for displaced standalone records only. A key hint
     * filters misses but never substitutes for a complete shape check. */
    Graph *records[RECORD_SPILL];
    uint16_t hints[RECORD_SPILL];
    unsigned used, next, probes;
    unsigned misses[2];
    int busy;
    unsigned long long compiled, written, read;
} GraphCache;

/* SysV (src, dst). Specialize offsets only. No object pointers, opcodes
 * from the pickle stream, or user values ever become machine code. */
VM_ASM_FRAGMENT(pg_enter, "endbr64");
VM_ASM_FRAGMENT(pg_byte, "movzbl 0x12345678(%rdi),%eax\nmov %al,0x12345678(%rsi)");
VM_ASM_FRAGMENT(pg_word, "movzwl 0x12345678(%rdi),%eax\nmov %ax,0x12345678(%rsi)");
VM_ASM_FRAGMENT(pg_float, "mov 0x12345678(%rdi),%rax\nbswap %rax\nmov %rax,0x12345678(%rsi)");
VM_ASM_FRAGMENT(pg_exit, "ret");
#undef VM_ASM_FRAGMENT

static void graph_free(Graph *g)
{
    if (!g) return;
    if (g->page) munmap(g->page, g->length);
    for (int i = 0; i < KEYS; ++i) {
        Py_XDECREF(g->outer[i]);
        Py_XDECREF(g->keys[i]);
    }
    PyMem_Free(g);
}

#define PART(name) vm_pg_##name##_start, vm_pg_##name##_end
static unsigned char *emit_part(unsigned char *p, const unsigned char *first,
                                const unsigned char *last)
{
    size_t n = (uintptr_t)last - (uintptr_t)first;
    memcpy(p, first, n);
    return p + n;
}

static int graph_compile(Graph *g)
{
    /* Only the writer needs machine code. Reserve entry, transfers and return. */
    size_t b = (uintptr_t)vm_pg_byte_end - (uintptr_t)vm_pg_byte_start;
    size_t w = (uintptr_t)vm_pg_word_end - (uintptr_t)vm_pg_word_start;
    size_t f = (uintptr_t)vm_pg_float_end - (uintptr_t)vm_pg_float_start;
    if (b != 13 || w != 14 || f != 17) return 0;
    size_t size = 16 + g->slots * 17;
    unsigned char *page = mmap(NULL, size, PROT_READ | PROT_WRITE,
                              MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) return 0;
    unsigned char *p = page;
    p = emit_part(p, PART(enter));
    for (int i = 0; i < g->slots; ++i) {
        /* NONE is a fixed opcode with no payload. */
        if (g->kind[i] == 'N') continue;
        uint32_t slot = i * sizeof(uint64_t), pos = g->offset[i];
        unsigned char *before = p;
        if (g->kind[i] == 'G') p = emit_part(p, PART(float));
        else if (g->kind[i] == 'M') p = emit_part(p, PART(word));
        else p = emit_part(p, PART(byte));
        memcpy(before + 3, &slot, 4);
        memcpy(p - 4, &pos, 4);
    }
    p = emit_part(p, PART(exit));
    __builtin___clear_cache((char *)page, (char *)p);
    if (mprotect(page, size, PROT_READ | PROT_EXEC) != 0) {
        munmap(page, size);
        return 0;
    }
    g->page = page;
    g->length = size;
    g->write = (Transfer)page;
    return 1;
}
#undef PART

static int graph_candidate(PyObject *x)
{
    return PyDict_CheckExact(x) ||
        (PyList_CheckExact(x) && PyList_GET_SIZE(x) >= 2 &&
         PyList_GET_SIZE(x) <= ROWS && PyDict_CheckExact(PyList_GET_ITEM(x, 0)));
}

/* Build a canonical protocol 4/5 frame from a narrow set of exact builtins.
 * This is never a general unpickler. All unrecognized shapes stay in CPython. */
static int graph_shape(Graph *g, PyObject *x, int proto)
{
    if (!graph_candidate(x)) return 0;
    g->protocol = proto;
    g->list = PyList_CheckExact(x);
    Py_ssize_t count = g->list ? PyList_GET_SIZE(x) : PyDict_GET_SIZE(x);
    if (count < 1 || count > (g->list ? ROWS : KEYS)) return 0;
    PyObject *k, *v, *seen[ROWS];
    Py_ssize_t pos = 0;
    g->collection = g->list || (PyDict_Next(x, &pos, &k, &v) && PyDict_CheckExact(v));
    if (g->collection && count < 2) return 0;
    g->count = g->collection ? (int)count : 1;
    int memo = 0, key_ids[KEYS], ids[ROWS];
    unsigned char *p = g->bytes;
#define EMIT(c) do { if (p == g->bytes + FRAME) return 0; *p++ = (c); } while (0)
#define KEY(dest, key) do { \
    if (!PyUnicode_CheckExact(key) || !PyUnicode_IS_COMPACT_ASCII(key) || \
        PyUnicode_GET_LENGTH(key) > 63) return 0; \
    (dest) = Py_NewRef(key); \
    EMIT(0x8c); EMIT((unsigned char)PyUnicode_GET_LENGTH(key)); \
    for (int t = 0; t < PyUnicode_GET_LENGTH(key); ++t) EMIT(PyUnicode_1BYTE_DATA(key)[t]); \
    EMIT(0x94); ++memo; \
} while (0)
    EMIT(0x80); EMIT(proto); EMIT(0x95);
    p += 8;
    if (g->collection) {
        EMIT(g->list ? ']' : '}'); EMIT(0x94); EMIT('('); ++memo;
    }
    pos = 0;
    for (int i = 0; i < g->count; ++i) {
        PyObject *d = x;
        if (g->list) d = PyList_GET_ITEM(x, i);
        else if (g->collection) {
            if (!PyDict_Next(x, &pos, &k, &d) || d == x) return 0;
            for (int j = 0; j < g->fields; ++j)
                if (k == g->keys[j]) return 0;
            KEY(g->outer[i], k);
        }
        if (!PyDict_CheckExact(d)) return 0;
        int r = 0;
        while (r < g->unique && seen[r] != d) ++r;
        g->row[i] = r;
        if (r < g->unique) {
            EMIT('h'); EMIT(ids[r]); continue;
        }
        ids[r] = memo++;
        seen[g->unique++] = d;
        Py_ssize_t fields = PyDict_GET_SIZE(d);
        if (fields < (g->collection ? 2 : 1) || fields > KEYS ||
            (r && fields != g->fields)) return 0;
        g->fields = (int)fields;
        EMIT('}'); EMIT(0x94);
        /* A one-entry dict uses SETITEM without a MARK. */
        if (fields > 1) EMIT('(');
        Py_ssize_t it = 0;
        for (int j = 0; j < g->fields; ++j) {
            if (!PyDict_Next(d, &it, &k, &v)) return 0;
            if (!r) {
                if (k == g->outer[0]) return 0;
                key_ids[j] = memo;
                KEY(g->keys[j], k);
            } else {
                if (k != g->keys[j]) return 0;
                EMIT('h'); EMIT(key_ids[j]);
            }
            if (g->slots == SLOTS) return 0;
            int n = g->slots++;
            if (PyLong_CheckExact(v)) {
                int overflow;
                long val = PyLong_AsLongAndOverflow(v, &overflow);
                if (overflow || (unsigned long)val > UINT16_MAX) return 0;
                g->kind[n] = val < 256 ? 'K' : 'M';
                EMIT(g->kind[n]);
                g->offset[n] = p - g->bytes;
                EMIT((unsigned char)val);
                if (val >= 256) EMIT((unsigned char)(val >> 8));
            } else if (PyFloat_CheckExact(v)) {
                uint64_t bits;
                double val = PyFloat_AS_DOUBLE(v);
                memcpy(&bits, &val, 8);
                EMIT('G'); g->kind[n] = 'G';
                g->offset[n] = p - g->bytes;
                for (int t = 7; t >= 0; --t) EMIT((unsigned char)(bits >> (8*t)));
            } else if (v == Py_None) {
                g->kind[n] = 'N';
                g->offset[n] = p - g->bytes;
                EMIT('N');
            } else if (PyBool_Check(v)) {
                g->kind[n] = 'B';
                g->offset[n] = p - g->bytes;
                EMIT(v == Py_True ? 0x88 : 0x89);
            } else return 0;
        }
        EMIT(fields == 1 ? 's' : 'u');
    }
    if (g->collection) EMIT(g->list ? 'e' : 'u');
    EMIT('.');
    g->size = p - g->bytes;
    uint64_t len = g->size - 11;
    memcpy(g->bytes + 3, &len, 8);
#undef EMIT
#undef KEY
    return 1;
}

/* Hint only. The full frame guard must still match every fixed byte. */
static inline uint16_t record_hint(const unsigned char *key, unsigned len)
{
    /* Length uses six bits and the final ASCII byte uses seven.
     * The remaining bits distinguish common same-suffix keys. */
    return len ? (uint16_t)((len << 10) | ((key[0] & 7) << 7) | key[len - 1]) : 0;
}

static void graph_learn(GraphCache *cache, PyObject *x, PyObject *data, int writing)
{
    if (!PyBytes_CheckExact(data) || !graph_candidate(x)) return;
    Py_ssize_t size = PyBytes_GET_SIZE(data);
    if (size < 16 || size > FRAME) return;
    const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(data);
    if (b[0] != 0x80 || (b[1] != 4 && b[1] != 5) || b[2] != 0x95) return;
    int list = PyList_CheckExact(x);
    if (++cache->misses[list] % 16) return;
    Graph *g = PyMem_Malloc(sizeof(Graph));
    if (!g) return;
    /* Shape construction fills the active row, slot, frame and mask
     * ranges. Only counters and ownership need initialization on entry,
     * including partial failure before the first key is retained. */
    g->unique = g->fields = g->slots = 0;
    memset(g->outer, 0, sizeof(g->outer));
    memset(g->keys, 0, sizeof(g->keys));
    g->page = NULL;
    g->write = NULL;
    g->write_failed = 0;
    if (!graph_shape(g, x, b[1]) || g->size != size || memcmp(g->bytes, b, size)) {
        graph_free(g);
        return;
    }
    g->scalar_writes = !writing && g->slots <= SCALAR_WRITE_SLOTS ? SCALAR_WRITE_WARMUP : 0;
    g->nullable = 0;
    memset(g->mask, 0xff, size);
    for (int i = 0; i < g->slots; ++i) {
        /* NEWTRUE and NEWFALSE differ only in bit zero. Validate the
         * other seven bits with the fixed bytes before running the JIT.
         * The writer still replaces the entire opcode on every dump. */
        if (g->kind[i] == 'B') {
            g->bytes[g->offset[i]] = 0x88;
            g->mask[g->offset[i]] = 0xfe;
            continue;
        }
        /* Keep all eight bits checked, including at a block boundary. */
        if (g->kind[i] == 'N') {
            g->nullable = 1;
            continue;
        }
        int width = g->kind[i] == 'G' ? 8 : g->kind[i] == 'M' ? 2 : 1;
        memset(g->bytes + g->offset[i], 0, width);
        memset(g->mask + g->offset[i], 0, width);
    }
    /* A new scalar key layout can evict a plan with exactly the same
     * transfers. graph_compile emits only slot offsets and widths, never
     * key bytes. Move the immutable mapping, keeping one owner throughout. */
    Graph *displaced = cache->previous[list];
    int retain = displaced && !displaced->collection;
    Graph *old = retain ? cache->records[cache->next] : displaced;
    if (!g->scalar_writes && old && old->write && !g->collection && !old->collection &&
        old->slots == g->slots &&
        !memcmp(old->kind, g->kind, g->slots) &&
        !memcmp(old->offset, g->offset, g->slots * sizeof(g->offset[0]))) {
        g->page = old->page;
        g->length = old->length;
        g->write = old->write;
        old->page = NULL;
    } else if (writing && !graph_compile(g)) {
        g->write_failed = 1;
    }
    graph_free(old);
    if (retain) {
        unsigned slot = cache->next;
        cache->records[slot] = displaced;
        PyObject *first = displaced->keys[0];
        cache->hints[slot] = record_hint(PyUnicode_1BYTE_DATA(first),
                                         PyUnicode_GET_LENGTH(first));
        cache->next = (slot + 1) % RECORD_SPILL;
        if (cache->used < RECORD_SPILL) ++cache->used;
    }
    cache->previous[list] = cache->plans[list];
    cache->plans[list] = g;
    ++cache->compiled;
}

/* Small read-trained plans can fill a frame from the validated slots
 * without an executable mapping during a short burst. A sustained
 * workload then switches to the ordinary compiled writer. */
#ifdef __GNUC__
__attribute__((noinline))
#endif
static PyObject *graph_scalar_write(Graph *g, const uint64_t *values)
{
    PyObject *out = PyBytes_FromStringAndSize((const char *)g->bytes, g->size);
    if (!out) return NULL;
    unsigned char *data = (unsigned char *)PyBytes_AS_STRING(out);
    for (int i = 0; i < g->slots; ++i) {
        unsigned char *payload = data + g->offset[i];
        switch (g->kind[i]) {
        case 'N':
            break;
        case 'G': {
            uint64_t bits = __builtin_bswap64(values[i]);
            memcpy(payload, &bits, sizeof(bits));
            break;
        }
        case 'M': {
            uint16_t word = (uint16_t)values[i];
            memcpy(payload, &word, sizeof(word));
            break;
        }
        default:
            *payload = (unsigned char)values[i];
        }
    }
    --g->scalar_writes;
    return out;
}

/* Specialize the two loops once per call, outside the row walk. */
#if defined(__GNUC__) && defined(__OPTIMIZE__)
__attribute__((always_inline))
#endif
static inline PyObject *graph_encode_rows(Graph *g, PyObject *x,
                                          int proto, int distinct)
{
    if (!g || proto != g->protocol) return NULL;
    if (g->collection && (g->list ? PyList_GET_SIZE(x) : PyDict_GET_SIZE(x)) != g->count)
        return NULL;
    PyObject *seen[ROWS], *k, *v;
    uint64_t values[SLOTS], occupied[4] = {0};
    int unique = 0, n = 0;
    Py_ssize_t pos = 0;
    for (int i = 0; i < g->count; ++i) {
        PyObject *d = x;
        if (g->list) d = PyList_GET_ITEM(x, i);
        else if (g->collection) {
            if (!PyDict_Next(x, &pos, &k, &d) || k != g->outer[i] || d == x) return NULL;
        }
        if (!distinct && g->row[i] < unique) {
            if (d != seen[g->row[i]]) return NULL;
            continue;
        }
        if (!PyDict_CheckExact(d) || PyDict_GET_SIZE(d) != g->fields) return NULL;
        int scan = 1;
        if (distinct) {
            /* A clear bit proves this row is new. Resolve collisions
             * by identity while all rows are live in the container. */
            unsigned bucket = ((uintptr_t)d >> 6) & 255;
            uint64_t bit = UINT64_C(1) << (bucket & 63);
            scan = (occupied[bucket >> 6] & bit) != 0;
            occupied[bucket >> 6] |= bit;
        }
        if (scan) {
            for (int j = 0; j < unique; ++j)
                if (d == seen[j]) return NULL;
        }
        seen[unique++] = d;
        Py_ssize_t it = 0;
        for (int j = 0; j < g->fields; ++j, ++n) {
            if (!PyDict_Next(d, &it, &k, &v) || k != g->keys[j]) return NULL;
            if (g->kind[n] == 'K' || g->kind[n] == 'M') {
                if (!PyLong_CheckExact(v)) return NULL;
#if PY_VERSION_HEX >= 0x030c0000 && PyLong_SHIFT >= 16
                /* Every uint16 fits a single digit on this build. */
                if (!PyUnstable_Long_IsCompact((PyLongObject *)v)) return NULL;
                long val = PyUnstable_Long_CompactValue((PyLongObject *)v);
#else
                int overflow;
                long val = PyLong_AsLongAndOverflow(v, &overflow);
                if (overflow) return NULL;
#endif
                /* A change of opcode would shift the rest of the frame. */
                if ((unsigned long)val > UINT16_MAX ||
                    (val < 256) != (g->kind[n] == 'K')) return NULL;
                values[n] = val;
            } else if (g->kind[n] == 'G') {
                if (!PyFloat_CheckExact(v)) return NULL;
                double val = PyFloat_AS_DOUBLE(v);
                memcpy(values + n, &val, 8);
            } else if (!distinct && g->kind[n] == 'N') {
                if (v != Py_None) return NULL;
            } else {
                if (!PyBool_Check(v)) return NULL;
                values[n] = v == Py_True ? 0x88 : 0x89;
            }
        }
    }
    /* Both writers consume the same validated slots. Allocation failure
     * leaves the read plan usable and subsequent dumps fall back. */
    if (!g->write) {
        if (g->scalar_writes) return graph_scalar_write(g, values);
        if (g->write_failed) return NULL;
        if (!graph_compile(g)) {
            g->write_failed = 1;
            return NULL;
        }
    }
    PyObject *out = PyBytes_FromStringAndSize((const char *)g->bytes, g->size);
    if (out) g->write(values, PyBytes_AS_STRING(out));
    return out;
}

static PyObject *graph_encode(Graph *g, PyObject *x, int proto)
{
    /* Short and shared plans benefit from the direct identity loop.
     * A plan with no aliases must still reject aliases in new input. */
    /* Keep NONE out of the tight distinct-row loop. The general loop
     * verifies both distinct and shared rows, including nullable ones. */
    if (g && g->count >= 16 && g->unique == g->count && !g->nullable)
        return graph_encode_rows(g, x, proto, 1);
    return graph_encode_rows(g, x, proto, 0);
}

/* A standalone record has no row aliases and no shared key memo.
 * Only here can equal exact ASCII keys replace the learned objects. */
#ifdef __GNUC__
__attribute__((noinline))
#endif
static PyObject *graph_retry_record(Graph *g, PyObject *d, int proto)
{
    if (!g || g->collection || proto != g->protocol ||
        PyDict_GET_SIZE(d) != g->fields) return NULL;
    int changed = 0;
    PyObject *keys[KEYS], *k;
    Py_ssize_t pos = 0;
    for (int j = 0; j < g->fields; ++j) {
        if (!PyDict_Next(d, &pos, &k, NULL)) return NULL;
        keys[j] = k;
        PyObject *key = g->keys[j];
        if (k != key) {
            if (!PyUnicode_CheckExact(k) || !PyUnicode_IS_COMPACT_ASCII(k) ||
                PyUnicode_GET_LENGTH(k) != PyUnicode_GET_LENGTH(key) ||
                memcmp(PyUnicode_1BYTE_DATA(k), PyUnicode_1BYTE_DATA(key),
                       PyUnicode_GET_LENGTH(k))) return NULL;
            changed = 1;
        }
    }
    if (!changed) return NULL;
    /* No callbacks above. The exact dict still owns each borrowed key.
     * Reuse these identities on future hits, even after loads trained the
     * plan. The normal encoder rechecks all value types and ranges. */
    for (int j = 0; j < g->fields; ++j)
        Py_SETREF(g->keys[j], Py_NewRef(keys[j]));
    return graph_encode(g, d, proto);
}

/* Read validated payloads directly, without a temporary array of slots.
 * BINFLOAT is big endian and both numeric payloads may be unaligned. */
static inline PyObject *graph_value(unsigned char kind,
                                    const unsigned char *payload)
{
    if (kind == 'G') {
        uint64_t bits;
        double val;
        memcpy(&bits, payload, sizeof(bits));
        bits = __builtin_bswap64(bits);
        memcpy(&val, &bits, sizeof(val));
        return PyFloat_FromDouble(val);
    }
    if (kind == 'N') return Py_NewRef(Py_None);
    if (kind == 'M') {
        /* BININT2 is little endian on this x86-64 backend. */
        uint16_t word;
        memcpy(&word, payload, sizeof(word));
        return PyLong_FromLong(word);
    }
    return kind == 'K' ? PyLong_FromLong(*payload)
                       : Py_NewRef(*payload == 0x88 ? Py_True : Py_False);
}

/* The shape guard admitted only compact ASCII. Keep CPython's empty and
 * one-character singletons, but never share longer keys between loads. */
static inline PyObject *graph_key(PyObject *key)
{
    const PyASCIIObject *ascii = (const PyASCIIObject *)key;
    Py_ssize_t len = ascii->length;
    /* Learned keys and PyUnicode_New(..., 127) use the compact ASCII
     * layout: the character data immediately follows PyASCIIObject. */
    const unsigned char *src = (const unsigned char *)(ascii + 1);
    if (len == 1)
        return PyUnicode_FromOrdinal(src[0]);
    if (len == 0)
        return PyUnicode_FromStringAndSize("", 0);
    PyObject *copy = PyUnicode_New(len, 127);
    if (copy) {
        unsigned char *dst = (unsigned char *)((PyASCIIObject *)copy + 1);
        /* Copy both ends of a short key. The overlapping bytes agree. */
        if (len < 4) {
            memcpy(dst, src, 2);
            dst[len - 1] = src[len - 1];
        } else if (len <= 8) {
            memcpy(dst, src, 4);
            memcpy(dst + len - 4, src + len - 4, 4);
        } else {
            memcpy(dst, src, len);
        }
        /* Same-interpreter exact compact ASCII, identical bytes. Transfer
         * only the cached hash to the unpublished, freshly allocated copy.
         * An unset hash (-1) still takes the normal dict hashing path. */
        ((PyASCIIObject *)copy)->hash = ascii->hash;
    }
    return copy;
}

/* A single record needs neither a row table nor a memo of shared keys. */
static PyObject *graph_record(Graph *g, const unsigned char *data)
{
    PyObject *row = _PyDict_NewPresized(g->fields);
    if (!row) return NULL;
    for (int j = 0; j < g->fields; ++j) {
        PyObject *key = graph_key(g->keys[j]);
        PyObject *v = key ? graph_value(g->kind[j], data + g->offset[j]) : NULL;
        int rc = v ? PyDict_SetItem(row, key, v) : -1;
        Py_XDECREF(v);
        Py_XDECREF(key);
        if (rc < 0) {
            Py_DECREF(row);
            return NULL;
        }
    }
    return row;
}

static inline __m128i graph_compare_block(const Graph *g, const unsigned char *data,
                                          int at)
{
    __m128i word, mask, pattern;
    memcpy(&word, data + at, 16);
    memcpy(&mask, g->mask + at, 16);
    memcpy(&pattern, g->bytes + at, 16);
    return _mm_cmpeq_epi8(_mm_and_si128(word, mask), pattern);
}

/* Validate every fixed byte, including the memo indices, before allocating.
 * Key strings are created anew once per stream, as in CPython. */
static PyObject *graph_decode(Graph *g, const unsigned char *data, Py_ssize_t size)
{
    if (!g || g->size != size) return NULL;
    /* Every learned frame is at least 16 bytes. Anchor the final
     * block at its end, overlapping the previous block when necessary.
     * This covers all bytes without reading past either buffer. */
    int last = g->size - 16;
    if (last <= 16) {
        /* Two overlapping blocks cover a short frame. A single mask
         * reduction checks both, including all bytes in the overlap. */
        __m128i first = graph_compare_block(g, data, 0);
        __m128i tail = graph_compare_block(g, data, last);
        if (_mm_movemask_epi8(_mm_and_si128(first, tail)) != 0xffff)
            return NULL;
    } else {
        for (int at = 0; ; at += 16) {
            if (at > last) at = last;
            if (_mm_movemask_epi8(graph_compare_block(g, data, at)) != 0xffff)
                return NULL;
            if (at == last) break;
        }
    }
    if (!g->collection) return graph_record(g, data);
    PyObject *keys[KEYS] = {NULL}, *rows[ROWS] = {NULL}, *result = NULL, *direct = NULL;
    int n = 0;
    for (int j = 0; j < g->fields; ++j) {
        keys[j] = graph_key(g->keys[j]);
        if (!keys[j]) goto done;
    }
    /* With no aliases each new row can move straight into the list.
     * Keep the list private until every slot is ready. */
    if (g->list && g->count == g->unique) {
        direct = PyList_New(g->count);
        if (!direct) goto done;
    }
    for (int i = 0; i < g->unique; ++i) {
        rows[i] = _PyDict_NewPresized(g->fields);
        if (!rows[i]) goto done;
        for (int j = 0; j < g->fields; ++j, ++n) {
            PyObject *v = graph_value(g->kind[n], data + g->offset[n]);
            if (!v) goto done;
            int rc = PyDict_SetItem(rows[i], keys[j], v);
            Py_DECREF(v);
            if (rc < 0) goto done;
        }
        if (direct) {
            PyList_SET_ITEM(direct, i, rows[i]);
            rows[i] = NULL;
        }
    }
    if (direct) {
        result = direct;
        direct = NULL;
    } else if (g->list) {
        result = PyList_New(g->count);
        if (result)
            for (int i = 0; i < g->count; ++i)
                PyList_SET_ITEM(result, i, Py_NewRef(rows[g->row[i]]));
    } else {
        result = _PyDict_NewPresized(g->count);
        if (!result) goto done;
        for (int i = 0; i < g->count; ++i) {
            PyObject *key = graph_key(g->outer[i]);
            int rc = key ? PyDict_SetItem(result, key, rows[g->row[i]]) : -1;
            Py_XDECREF(key);
            if (rc < 0) { Py_CLEAR(result); break; }
        }
    }
done:
    Py_XDECREF(direct);
    for (int i = 0; i < g->fields; ++i) Py_XDECREF(keys[i]);
    for (int i = 0; i < g->unique; ++i) Py_XDECREF(rows[i]);
    return result;
}

/* Stop scanning a cold FIFO on every unsupported record. Probe again
 * periodically even if CPython rejects the input without learning. Also
 * check before the sixteenth learnable miss to avoid duplicate plans. */
static inline int record_probe(GraphCache *cache)
{
    if (!cache->used) return 0;
    unsigned n = cache->probes++;
    return n < 32 || n % 16 == 15 || cache->misses[0] % 16 == 15;
}

static PyObject *record_encode_miss(GraphCache *cache, PyObject *d, int proto)
{
    Py_ssize_t pos = 0;
    PyObject *key;
    if (!PyDict_Next(d, &pos, &key, NULL) || !PyUnicode_CheckExact(key) ||
        !PyUnicode_IS_COMPACT_ASCII(key) || PyUnicode_GET_LENGTH(key) > 63)
        return NULL;
    uint16_t hint = record_hint(PyUnicode_1BYTE_DATA(key), PyUnicode_GET_LENGTH(key));
    for (unsigned i = 0; i < cache->used; ++i) {
        if (cache->hints[i] != hint) continue;
        Graph *g = cache->records[i];
        PyObject *r = graph_encode(g, d, proto);
        if (!r && !PyErr_Occurred()) r = graph_retry_record(g, d, proto);
        if (r || PyErr_Occurred()) return r;
    }
    return NULL;
}

static PyObject *record_decode_miss(GraphCache *cache, const unsigned char *b,
                                    Py_ssize_t len)
{
    if (len < 16) return NULL;
    int key_start = b[13] == '(' ? 14 : 13;
    unsigned length = b[key_start + 1];
    if (b[key_start] != 0x8c || length > 63 || len - key_start - 2 < length)
        return NULL;
    uint16_t hint = record_hint(b + key_start + 2, length);
    for (unsigned i = 0; i < cache->used; ++i) {
        if (cache->hints[i] != hint) continue;
        PyObject *r = graph_decode(cache->records[i], b, len);
        if (r || PyErr_Occurred()) return r;
    }
    return NULL;
}
