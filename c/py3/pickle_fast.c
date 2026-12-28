/* Bounded pickle fast paths. Only exact builtins, no callbacks while
 * reading borrowed references. All other inputs go to the original module. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <string.h>

#if defined(__linux__) && defined(__x86_64__) && !defined(Py_GIL_DISABLED)
#define GRAPH_JIT 1
#include "pickle-graph.h"
#endif

typedef struct {
#ifdef GRAPH_JIT
    GraphCache graph;
#endif
    PyObject *dumps, *loads;
} State;

#ifndef Py_GIL_DISABLED
typedef struct {
    PyObject *seen[256];
    unsigned char bytes[8192];
    size_t pos;
} Writer;

static inline int list_int32(PyObject *v, uint32_t *out)
{
    int overflow = 0;
    long value = PyLong_AsLongAndOverflow(v, &overflow);
    if (overflow || value < INT32_MIN || value > INT32_MAX) return 0;
    *out = (uint32_t)value;
    return 1;
}

/* Caller reserves five bytes for the longest encoding. */
static inline unsigned char *put_int32(unsigned char *p, uint32_t u)
{
    if (u <= 255) {
        *p++ = 'K';
        *p++ = (unsigned char)u;
    } else if (u <= 65535) {
        *p++ = 'M';
        *p++ = (unsigned char)u;
        *p++ = (unsigned char)(u >> 8);
    } else {
        *p++ = 'J';
        for (int j = 0; j < 4; ++j)
            *p++ = (unsigned char)(u >> (8*j));
    }
    return p;
}

static int put_list(Writer *w, PyObject *x, unsigned depth) {
    if (depth > 16 || !PyList_CheckExact(x)) return 0;
    Py_ssize_t n = PyList_GET_SIZE(x);
    if (n < 2 || n > 999 || w->pos + 4 > sizeof(w->bytes)) return 0;
    /* A cheap rejection before scanning a longer list. */
    if (n >= 32) {
        Py_ssize_t probes[] = {n - 1, n / 2};
        for (int i = 0; i < 2; ++i) {
            PyObject *v = PyList_GET_ITEM(x, probes[i]);
            if (!PyLong_CheckExact(v)) {
                if (!PyList_CheckExact(v)) return 0;
                continue;
            }
#if PY_VERSION_HEX >= 0x030c0000
            /* Compact CPython integers already fit the BININT range. */
            if (n <= 64 && PyUnstable_Long_IsCompact((PyLongObject *)v)) continue;
#endif
            uint32_t u;
            if (!list_int32(v, &u)) return 0;
        }
    }
    size_t index = ((uintptr_t)x >> 6) & 255;
    for (int k = 0; ; k++, index = (index + 1) & 255) {
        if (k == 256 || w->seen[index] == x) return 0;
        if (!w->seen[index]) { w->seen[index] = x; break; }
    }
    w->bytes[w->pos++] = ']';
    w->bytes[w->pos++] = 0x94;
    w->bytes[w->pos++] = '(';
    Py_ssize_t i = 0;
#if PY_VERSION_HEX >= 0x030c0000
    /* Reserve the worst case plus APPENDS for the integer prefix.
     * Compact digits fit signed BININT. Keep checked conversion for
     * wider values, including those interleaved with compact ints. */
    if (5 * (size_t)n + 1 <= sizeof(w->bytes) - w->pos) {
        unsigned char *p = w->bytes + w->pos;
        for (; i < n; ++i) {
            PyObject *v = PyList_GET_ITEM(x, i);
            if (!PyLong_CheckExact(v)) break;
            uint32_t u;
            if (PyUnstable_Long_IsCompact((PyLongObject *)v)) {
                u = (uint32_t)PyUnstable_Long_CompactValue((PyLongObject *)v);
            } else if (!list_int32(v, &u)) return 0;
            p = put_int32(p, u);
        }
        w->pos = (size_t)(p - w->bytes);
    }
#endif
    for (; i < n; ++i) {
        PyObject *v = PyList_GET_ITEM(x, i);
        if (PyLong_CheckExact(v)) {
            if (w->pos + 5 > sizeof(w->bytes)) return 0;
            uint32_t u;
            if (!list_int32(v, &u)) return 0;
            w->pos = (size_t)(put_int32(w->bytes + w->pos, u) - w->bytes);
        } else if (!put_list(w, v, depth + 1)) return 0;
    }
    if (w->pos >= sizeof(w->bytes)) return 0;
    w->bytes[w->pos++] = 'e';
    return 1;
}

static PyObject *finish_list_frame(unsigned char *bytes, size_t pos, int protocol)
{
    bytes[0] = 0x80;
    bytes[1] = (unsigned char)protocol;
    bytes[2] = 0x95;
    bytes[pos++] = '.';
    uint64_t size = pos - 11;
    for (int i = 0; i < 8; ++i)
        bytes[3 + i] = (unsigned char)(size >> (8 * i));
    return PyBytes_FromStringAndSize((const char *)bytes, pos);
}

enum { SHORT_FLAT_LIMIT = 16 };

/* Short exact integer lists need no list-identity table. The complete
 * worst-case frame fits on the stack, including APPENDS and STOP. */
static PyObject *encode_short_flat(PyObject *x, Py_ssize_t n, int protocol)
{
    uint32_t values[SHORT_FLAT_LIMIT];
    /* Check the tail first so a late mixed item does not duplicate writes
     * before falling back to the list writer with memo tracking. */
    for (Py_ssize_t i = n; i-- > 0;) {
        PyObject *v = PyList_GET_ITEM(x, i);
        if (!PyLong_CheckExact(v)) return NULL;
#if PY_VERSION_HEX >= 0x030c0000
        if (PyUnstable_Long_IsCompact((PyLongObject *)v)) {
            values[i] = (uint32_t)PyUnstable_Long_CompactValue((PyLongObject *)v);
            continue;
        }
#endif
        if (!list_int32(v, &values[i])) return NULL;
    }
    unsigned char bytes[11 + 3 + 5 * SHORT_FLAT_LIMIT + 2];
    unsigned char *p = bytes + 11;
    *p++ = ']';
    *p++ = 0x94;
    *p++ = '(';
    for (Py_ssize_t i = 0; i < n; ++i)
        p = put_int32(p, values[i]);
    *p++ = 'e';
    return finish_list_frame(bytes, (size_t)(p - bytes), protocol);
}

static PyObject *encode(PyObject *x, int protocol)
{
    Writer w;
    w.pos = 11;
    memset(w.seen, 0, sizeof(w.seen));
    /* The outer APPENDS can occupy the last byte. Reserve room for STOP
     * or let the original pickler handle the entire object. */
    if (!put_list(&w, x, 0) || w.pos >= sizeof(w.bytes))
        return NULL;
    return finish_list_frame(w.bytes, w.pos, protocol);
}

/* Only accept one complete 4/5 frame of EMPTY_LIST MEMOIZE MARK
 * (BININT1 | BININT2 | BININT | list)+ APPENDS. There is no object lookup or user code.
 * The cursor never advances beyond the frame. A miss discards the
 * partial result and CPython sees the untouched original argument. */
static PyObject *read_list(const unsigned char **cursor,
                           const unsigned char *end, unsigned depth)
{
    const unsigned char *p = *cursor;
    if (depth > 16 || end - p < 4 || p[0] != ']' ||
        p[1] != 0x94 || p[2] != '(')
        return NULL;
    p += 3;
    const unsigned char *start = p;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    /* Check eight BININT1 tags at a time. Payload bytes are unrestricted.
     * A mismatched block stays for the scalar parser and its bounds checks. */
    if (*p == 'K') {
        while (end - p >= 16) {
            uint64_t left, right;
            memcpy(&left, p, sizeof(left));
            memcpy(&right, p + sizeof(left), sizeof(right));
            left ^= UINT64_C(0x004b004b004b004b);
            right ^= UINT64_C(0x004b004b004b004b);
            if ((left | right) & UINT64_C(0x00ff00ff00ff00ff))
                break;
            p += 16;
        }
    }
#endif
    while (end - p >= 2 && *p == 'K')
        p += 2;
    Py_ssize_t small = (p - start) / 2, n = small;
    const unsigned char *wide = p;
    while (p < end && (*p == 'M' || *p == 'K' || *p == 'J')) {
        int width = *p == 'J' ? 5 : (*p == 'M' ? 3 : 2);
        if (end - p < width)
            return NULL;
        p += width;
        ++n;
    }
    if (p == end || (*p != 'e' && *p != ']'))
        return NULL;
    PyObject *out = PyList_New(n);
    if (out == NULL)
        return NULL;
    for (Py_ssize_t i = 0; i < small; ++i) {
        PyObject *v = PyLong_FromLong(start[2*i + 1]);
        if (v == NULL)
            goto miss;
        PyList_SET_ITEM(out, i, v);
    }
    for (Py_ssize_t i = small; i < n; ++i) {
        unsigned char op = *wide++;
        long value = *wide++;
        if (op != 'K')
            value |= (long)*wide++ << 8;
        if (op == 'J') {
            value |= (long)*wide++ << 16;
            long high = *wide++;
            value += (high < 128 ? high : high - 256) * 16777216L;
        }
        PyObject *v = PyLong_FromLong(value);
        if (!v)
            goto miss;
        PyList_SET_ITEM(out, i, v);
    }
    while (p < end && *p == ']') {
        PyObject *child = read_list(&p, end, depth + 1);
        if (child == NULL)
            goto miss;
        int rc = PyList_Append(out, child);
        Py_DECREF(child);
        if (rc < 0)
            goto miss;
    }
    if (p == end || *p != 'e')
        goto miss;
    *cursor = p + 1;
    return out;
miss:
    Py_DECREF(out);
    return NULL;
}

static PyObject *decode(PyObject *data)
{
    Py_ssize_t n = PyBytes_GET_SIZE(data);
    if (n < 16 || n > 8192)
        return NULL;
    const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(data);
    if (b[0] != 0x80 || (b[1] != 4 && b[1] != 5) || b[2] != 0x95 ||
        b[n-1] != '.' || b[n-2] != 'e' || b[11] != ']')
        return NULL;
    uint64_t length = 0;
    for (int i = 0; i < 8; ++i)
        length |= (uint64_t)b[3+i] << (8*i);
    if (length != (uint64_t)(n-11))
        return NULL;
    const unsigned char *p = b + 11, *end = b + n - 1;
    PyObject *result = read_list(&p, end, 0);
    if (p != end)
        Py_CLEAR(result);
    return result;
}

static int protocol_number(PyObject *const *args, Py_ssize_t n, PyObject *kw)
{
    if (kw && (n != 1 || PyTuple_GET_SIZE(kw) != 1 ||
               PyUnicode_CompareWithASCIIString(PyTuple_GET_ITEM(kw, 0), "protocol")))
        return 0;
    if (n == 1 && (!kw || args[1] == Py_None))
        return PY_VERSION_HEX >= 0x030e0000 ? 5 : 4;
    if ((n == 2 || (n == 1 && kw)) && PyLong_CheckExact(args[1])) {
        int overflow = 0;
        long v = PyLong_AsLongAndOverflow(args[1], &overflow);
        if (!overflow && (v == 4 || v == 5 || v == -1))
            return v == 4 ? 4 : 5;
    }
    return 0;
}
#endif

static PyObject *dumps(PyObject *mod, PyObject *const *args,
                       Py_ssize_t n, PyObject *kw)
{
    State *s = PyModule_GetState(mod);
    if (!s || !s->dumps)
        return PyErr_Format(PyExc_RuntimeError, "missing pickle.dumps");
#ifndef Py_GIL_DISABLED
#ifdef GRAPH_JIT
    if (n && !s->graph.busy && graph_candidate(args[0])) {
        int proto = protocol_number(args, n, kw);
        if (proto) {
            GraphCache *cache = &s->graph;
            cache->busy = 1;
            int list = PyList_CheckExact(args[0]);
            PyObject *r = graph_encode(cache->plans[list], args[0], proto);
            if (!r && cache->previous[list] && !PyErr_Occurred())
                r = graph_encode(cache->previous[list], args[0], proto);
            /* Keep content checks off the identity path. Only retry
             * standalone dictionaries after both identity guards miss. */
            if (!r && !list && !PyErr_Occurred()) {
                r = graph_retry_record(cache->plans[0], args[0], proto);
                if (!r && cache->previous[0] && !PyErr_Occurred())
                    r = graph_retry_record(cache->previous[0], args[0], proto);
                if (!r && !PyErr_Occurred() && record_probe(cache)) {
                    r = record_encode_miss(cache, args[0], proto);
                }
            }
            /* Re-enable probing when a plan actually pays off. Merely
             * learning a new shape is common on streams with no reuse. */
            if (r && cache->probes && !list) cache->probes = 0;
            cache->busy = 0;
            if (r) ++cache->written;
            if (r || PyErr_Occurred()) return r;
            r = PyObject_Vectorcall(s->dumps, args, n, kw);
            if (r) graph_learn(cache, args[0], r, 1);
            return r;
        }
    }
#endif
    if (n && PyList_CheckExact(args[0])) {
        int protocol = protocol_number(args, n, kw);
        if (protocol) {
            Py_ssize_t size = PyList_GET_SIZE(args[0]);
            if (size >= 2 && size <= SHORT_FLAT_LIMIT &&
                PyLong_CheckExact(PyList_GET_ITEM(args[0], size - 1)) &&
                PyLong_CheckExact(PyList_GET_ITEM(args[0], 0))) {
                PyObject *result = encode_short_flat(args[0], size, protocol);
                if (result || PyErr_Occurred())
                    return result;
            }
            PyObject *result = encode(args[0], protocol);
            if (result || PyErr_Occurred())
                return result;
        }
    }
#endif
    return PyObject_Vectorcall(s->dumps, args, n, kw);
}

static PyObject *loads(PyObject *mod, PyObject *const *args,
                       Py_ssize_t n, PyObject *kw)
{
    State *s = PyModule_GetState(mod);
    if (!s || !s->loads)
        return PyErr_Format(PyExc_RuntimeError, "missing pickle.loads");
#ifndef Py_GIL_DISABLED
    if (n == 1 && !kw && PyBytes_CheckExact(args[0])) {
#ifdef GRAPH_JIT
        const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(args[0]);
        Py_ssize_t len = PyBytes_GET_SIZE(args[0]);
        if (!s->graph.busy && len >= 16 && len <= FRAME &&
            (b[11] == '}' || (b[11] == ']' && b[14] == '}'))) {
            GraphCache *cache = &s->graph;
            cache->busy = 1;
            int list = b[11] == ']';
            PyObject *r = graph_decode(cache->plans[list], b, len);
            if (!r && cache->previous[list] && !PyErr_Occurred())
                r = graph_decode(cache->previous[list], b, len);
            if (!r && !list && !PyErr_Occurred() && record_probe(cache)) {
                r = record_decode_miss(cache, b, len);
            }
            /* Re-enable probing when a plan actually pays off. Merely
             * learning a new shape is common on streams with no reuse. */
            if (r && cache->probes && !list) cache->probes = 0;
            cache->busy = 0;
            if (r) ++cache->read;
            if (r || PyErr_Occurred()) return r;
            r = PyObject_Vectorcall(s->loads, args, n, kw);
            if (r) graph_learn(cache, r, args[0], 0);
            return r;
        }
#endif
        PyObject *result = decode(args[0]);
        if (result || PyErr_Occurred())
            return result;
    }
#endif
    return PyObject_Vectorcall(s->loads, args, n, kw);
}

static int init(PyObject *mod)
{
    State *s = PyModule_GetState(mod);
    PyObject *pickle = PyImport_ImportModule("_pickle");
    if (!pickle)
        return -1;
    s->dumps = PyObject_GetAttrString(pickle, "dumps");
    if (s->dumps)
        s->loads = PyObject_GetAttrString(pickle, "loads");
    Py_DECREF(pickle);
    return s->dumps && s->loads ? 0 : -1;
}

static int traverse(PyObject *mod, visitproc visit, void *arg)
{
    State *s = PyModule_GetState(mod);
    Py_VISIT(s->dumps);
    Py_VISIT(s->loads);
    return 0;
}

static int clear(PyObject *mod)
{
    State *s = PyModule_GetState(mod);
#ifdef GRAPH_JIT
    for (unsigned i = 0; i < s->graph.used; ++i) {
        graph_free(s->graph.records[i]);
        s->graph.records[i] = NULL;
    }
    s->graph.used = s->graph.next = s->graph.probes = 0;
    for (int i = 0; i < 2; ++i) {
        graph_free(s->graph.plans[i]);
        s->graph.plans[i] = NULL;
        graph_free(s->graph.previous[i]);
        s->graph.previous[i] = NULL;
    }
#endif
    Py_CLEAR(s->dumps);
    Py_CLEAR(s->loads);
    return 0;
}

static PyObject *graph_stats(PyObject *mod, PyObject *unused)
{
#ifdef GRAPH_JIT
    GraphCache *c = &((State *)PyModule_GetState(mod))->graph;
    return Py_BuildValue("(KKK)", c->compiled, c->written, c->read);
#else
    Py_RETURN_NONE;
#endif
}

static void release_state(void *mod) { clear((PyObject *)mod); }

static PyMethodDef methods[] = {
    {"_graph_stats", graph_stats, METH_NOARGS, "Native plans, dump hits and load hits."},
    {"dumps", (PyCFunction)(void(*)(void))dumps, METH_FASTCALL | METH_KEYWORDS,
     "dumps($module, /, obj, protocol=None, *, fix_imports=True, buffer_callback=None)\n--\n\nSerialize an object."},
    {"loads", (PyCFunction)(void(*)(void))loads, METH_FASTCALL | METH_KEYWORDS,
     "loads($module, data, /, *, fix_imports=True, encoding='ASCII', errors='strict', buffers=())\n--\n\nDeserialize trusted pickle data."},
    {NULL}
};
static PyModuleDef_Slot slots[] = {
    {Py_mod_exec, init},
#if PY_VERSION_HEX >= 0x030c0000
    {Py_mod_multiple_interpreters, Py_MOD_PER_INTERPRETER_GIL_SUPPORTED},
#endif
#ifdef Py_GIL_DISABLED
    {Py_mod_gil, Py_MOD_GIL_NOT_USED},
#endif
    {0, NULL}
};
static struct PyModuleDef def = {
    PyModuleDef_HEAD_INIT, "_pickle_fast", NULL, sizeof(State),
    methods, slots, traverse, clear, release_state
};
PyMODINIT_FUNC PyInit__pickle_fast(void) { return PyModuleDef_Init(&def); }
