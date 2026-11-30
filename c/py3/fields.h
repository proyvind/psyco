/* Guarded object operations for the CPython 3.15 GIL frame ABI. */
#include "internal/pycore_dict.h"

enum { MAX_FIELDS = 8, FIELD_CACHE_SIZE = 4 };
enum { FIELD_NEGATE = 1, FIELD_RETURN_TRUE = 2, FIELD_RETURN_FALSE = 4 };

typedef struct {
    unsigned int version;
    int required;
    uint8_t indices[MAX_FIELDS];
} FieldLayout;

typedef PyObject *(*FieldReader)(PyObject **, const uint8_t *, PyObject *, PyObject *);

typedef struct {
#if INLINE_NATIVE
    FieldReader reader;
    size_t bytes;
#endif
    PyObject *terms, *global;
    int index_arg, guard_none;
    int count, writes, return_self;
    unsigned int next;
    FieldLayout layouts[FIELD_CACHE_SIZE];
    union {
        unsigned char flags[MAX_FIELDS];
        PyObject *values[MAX_FIELDS];  /* Immortal constants. */
    } action;
} FieldPlan;

#if INLINE_NATIVE
#include "field-code.h"
#endif

static FieldPlan *compile_fields(PyCodeObject *code, PyObject *plan)
{
    const char *kind;
    PyObject *terms, *ret;
    if (!PyArg_ParseTuple(plan, "sO!O", &kind, &PyTuple_Type, &terms, &ret))
        return NULL;
    Py_ssize_t count = PyTuple_GET_SIZE(terms);
    int writes = strcmp(kind, "write_fields") == 0;
    int indexed = strcmp(kind, "index_field") == 0;
    if ((!writes && !indexed && strcmp(kind, "read_fields")) || count < 1 || count > MAX_FIELDS ||
        (writes && !PyBool_Check(ret)) || (!writes && !indexed && ret != Py_None))
        return NULL;
    FieldPlan *p = PyMem_Calloc(1, sizeof(*p));
    if (!p) {
        PyErr_NoMemory();
        return NULL;
    }
    if (indexed) {
        PyObject *name, *guard;
        if (count != 1 || !PyTuple_CheckExact(ret) ||
            !PyArg_ParseTuple(ret, "O!iO!", &PyUnicode_Type, &name, &p->index_arg, &PyBool_Type, &guard) ||
            !PyUnicode_CheckExact(name) || p->index_arg < 0 ||
            p->index_arg >= code->co_argcount + code->co_kwonlyargcount)
            goto reject;
        p->global = name;  /* Owned after the plan is validated. */
        p->guard_none = guard == Py_True;
    }
    p->count = (int)count;
    p->writes = writes;
    p->return_self = ret == Py_True;
    for (int i = 0; i < p->count; i++) {
        PyObject *term = PyTuple_GET_ITEM(terms, i);
        if (!PyTuple_CheckExact(term) || PyTuple_GET_SIZE(term) != 2 ||
            !PyUnicode_CheckExact(PyTuple_GET_ITEM(term, 0)))
            goto reject;
        PyObject *action = PyTuple_GET_ITEM(term, 1);
        if (writes) {
            if (action != Py_None && !PyBool_Check(action))
                goto reject;
            p->action.values[i] = action;
        } else {
            if (!PyLong_CheckExact(action))
                goto reject;
            long flags = PyLong_AsLong(action);
            if (flags < 0 || flags > 5 ||
                (i + 1 == count ? flags >= FIELD_RETURN_TRUE : flags < FIELD_RETURN_TRUE))
                goto reject;
            p->action.flags[i] = (unsigned char)flags;
        }
    }
    Py_XINCREF(p->global);
    p->terms = Py_NewRef(terms);
#if INLINE_NATIVE
    if (!writes && p->count > 1)
        emit_field_reader(p);
#endif
    return p;
reject:
    PyMem_Free(p);
    return NULL;
}

static void free_fields(FieldPlan *p)
{
    if (p) {
#if INLINE_NATIVE
        if (p->reader)
            munmap((void *)p->reader, p->bytes);
#endif
        Py_XDECREF(p->global);
        Py_DECREF(p->terms);
        PyMem_Free(p);
    }
}

static FieldLayout *resolve_fields(FieldPlan *p, PyTypeObject *type)
{
    if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) ||
        !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) ||
        (p->writes ? type->tp_setattro != PyObject_GenericSetAttr
                   : type->tp_getattro != PyObject_GenericGetAttr))
        return NULL;
    PyDictKeysObject *keys = ((PyHeapTypeObject *)type)->ht_cached_keys;
    FieldLayout found = {0};
    for (int i = 0; i < p->count; i++) {
        PyObject *name = PyTuple_GET_ITEM(PyTuple_GET_ITEM(p->terms, i), 0);
        PyObject *descr = _PyType_LookupRefAndVersion(type, name, &found.version);
        if (descr || !found.version) {
            Py_XDECREF(descr);
            return NULL;
        }
        Py_ssize_t k = _PyDictKeys_StringLookupSplit(keys, name);
        if (k < 0 || k >= SHARED_KEYS_MAX_SIZE)
            return NULL;
        found.indices[i] = (uint8_t)k;
        if (k >= found.required)
            found.required = (int)k + 1;
    }
    FieldLayout *layout = &p->layouts[p->next++ % FIELD_CACHE_SIZE];
    *layout = found;
    return layout;
}

/* The GIL protects the layout and the inline values for this entire call.
 * A guard miss leaves the Python frame and the receiver untouched. */
static PyObject *run_fields(FieldPlan *p, PyObject *globals, const _PyStackRef *locals)
{
    PyObject *obj;
    if (p->global) {
        if (!PyDict_CheckExact(globals) || !DK_IS_UNICODE(((PyDictObject *)globals)->ma_keys))
            return NULL;
        obj = PyDict_GetItemWithError(globals, p->global);
        if (!obj)
            return NULL;
    } else {
        _PyStackRef ref = locals[0];
        if (PyStackRef_IsNullOrInt(ref))
            return NULL;
        obj = PyStackRef_AsPyObjectBorrow(ref);
    }
    PyTypeObject *type = Py_TYPE(obj);
    unsigned int version = type->tp_version_tag;
    FieldLayout *layout = NULL;
    if (version) {
        for (int k = 0; k < FIELD_CACHE_SIZE; k++) {
            if (p->layouts[k].version == version) {
                layout = &p->layouts[k];
                break;
            }
        }
    }
    if (!layout && !(layout = resolve_fields(p, type)))
        return NULL;
    PyDictValues *values = _PyObject_InlineValues(obj);
    if (!values->valid || layout->required > values->capacity)
        return NULL;
    if (p->global) {
        _PyStackRef ref = locals[p->index_arg];
        if (PyStackRef_IsNullOrInt(ref))
            return NULL;
        PyObject *key = PyStackRef_AsPyObjectBorrow(ref);
        PyObject *seq = values->values[layout->indices[0]];
        if (!seq || !PyLong_CheckExact(key) || !PyUnstable_Long_IsCompact((PyLongObject *)key))
            return NULL;
        Py_ssize_t index = PyUnstable_Long_CompactValue((PyLongObject *)key);
        if (!PyList_CheckExact(seq) && !PyTuple_CheckExact(seq))
            return NULL;
        Py_ssize_t length = Py_SIZE(seq);
        if (index < 0)
            index += length;
        if (index < 0 || index >= length)
            return NULL;
        PyObject *item = PyList_CheckExact(seq) ? PyList_GET_ITEM(seq, index) : PyTuple_GET_ITEM(seq, index);
        return item == Py_None && p->guard_none ? NULL : Py_NewRef(item);
    }
    if (p->writes) {
        if (_PyObject_GetManagedDict(obj))
            return NULL;
        /* Check every old value before the first write. Replacing an object
         * with a finalizer must run with a visible, correctly positioned frame. */
        for (int i = 0; i < p->count; i++) {
            int k = layout->indices[i];
            PyObject *old = values->values[k];
            if (old && old != Py_None && old != Py_True && old != Py_False)
                return NULL;
        }
        for (int i = 0; i < p->count; i++) {
            int k = layout->indices[i];
            if (!values->values[k])
                _PyDictValues_AddToInsertionOrder(values, k);
            Py_XSETREF(values->values[k], Py_NewRef(p->action.values[i]));
        }
        return Py_NewRef(p->return_self ? obj : Py_None);
    }
#if INLINE_NATIVE
    if (p->reader)
        return Py_XNewRef(p->reader(values->values, layout->indices, Py_True, Py_False));
#endif
    for (int i = 0; i < p->count; i++) {
        int k = layout->indices[i];
        PyObject *value = values->values[k];
        unsigned int flags = p->action.flags[i];
        if (!flags)
            return Py_XNewRef(value);
        if (value != Py_True && value != Py_False)
            return NULL;
        int truth = (value == Py_True) ^ (flags & FIELD_NEGATE);
        if (i + 1 == p->count || (truth ? flags & FIELD_RETURN_TRUE : flags & FIELD_RETURN_FALSE))
            return PyBool_FromLong(truth);
    }
    return NULL;
}
