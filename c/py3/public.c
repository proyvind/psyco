/* Public-API adapter for CPython 3.10-3.14 and free-threaded 3.15. The native backends and
 * checked control-flow graph are shared with the 3.15 frame evaluator. */
#include <Python.h>
#include <stddef.h>
#if PY_VERSION_HEX < 0x030B0000
#include <code.h>
#endif
#include "native.h"
#include "function.h"

typedef struct {
    PyObject_HEAD
    vectorcallfunc vectorcall;
    Program *program;
    PyObject *keyword_index;
    int nargs, locals, maxstack;
} Compiled;
static unsigned long long compiled_count, entered_count;
#ifdef Py_GIL_DISABLED
#define INCREMENT(n) ((void)__atomic_add_fetch(&(n), 1, __ATOMIC_RELAXED))
#define COUNT(n) __atomic_load_n(&(n), __ATOMIC_RELAXED)
#else
#define INCREMENT(n) ((void)++(n))
#define COUNT(n) (n)
#endif

/* Stack storage is per call. Never retain values or borrow from a mutable
 * caller dictionary. The private plan contains only exact str -> int. */
#define PLAN_LIMIT 16
static PyObject *invoke_bound(Compiled *self, PyObject *const *args, Py_ssize_t n,
                              PyObject *kwnames, PyObject *defaults)
{
    Py_ssize_t nk = kwnames ? PyTuple_GET_SIZE(kwnames) : 0;
    Py_ssize_t total = self->nargs + (self->program->batch == GROUPED_ROWS ? 2 : 0);
    if (defaults) {
        if (!nk || !PyTuple_CheckExact(defaults) || n + nk >= total)
            Py_RETURN_NOTIMPLEMENTED;
    } else if (n + nk != total)
        Py_RETURN_NOTIMPLEMENTED;
    PyObject *ordered[PLAN_LIMIT];
    if (nk) {
        if (!self->keyword_index || total > PLAN_LIMIT)
            Py_RETURN_NOTIMPLEMENTED;
        for (Py_ssize_t i = 0; i < n; i++)
            ordered[i] = args[i];
        for (Py_ssize_t i = n; i < total; i++)
            ordered[i] = NULL;
        for (Py_ssize_t i = 0; i < nk; i++) {
            PyObject *key = PyTuple_GET_ITEM(kwnames, i);
            if (!PyUnicode_CheckExact(key))
                Py_RETURN_NOTIMPLEMENTED;
            /* This table is never modified after publication. */
            PyObject *index = PyDict_GetItemWithError(self->keyword_index, key);
            if (!index) {
                if (PyErr_Occurred())
                    return NULL;
                Py_RETURN_NOTIMPLEMENTED;
            }
            Py_ssize_t slot = PyLong_AsSsize_t(index);
            if (slot < n || slot >= total || ordered[slot])
                Py_RETURN_NOTIMPLEMENTED;
            ordered[slot] = args[n + i];
        }
        if (defaults) {
            /* The caller owns this tuple for the entire call. Defaults
             * align to the right, including after __defaults__ replacement. */
            Py_ssize_t first = total - PyTuple_GET_SIZE(defaults);
            for (Py_ssize_t i = n; i < total; i++) {
                if (!ordered[i]) {
                    if (i < first)
                        Py_RETURN_NOTIMPLEMENTED;
                    ordered[i] = PyTuple_GET_ITEM(defaults, i - first);
                }
            }
        }
        args = ordered;
    }
    uintptr_t events = 0;
    /* On releases without direct access to the evaluator's pending-event
     * word, bound speculative work before replaying in CPython. */
    PollState poll = {&events, 65536};
    if (self->program->batch || self->program->reduction) {
        PyObject *result = NULL;
        PyObject *const *a = args;
        int status;
        if (self->program->batch == GROUPED_ROWS)
            status = group_rows(a[2], a[3], a[0], a[1], &poll, &result);
        else if (self->program->batch == BYTE_LOOP)
            status = run_byte_loop(self->program, a, &poll, &result);
        else if (self->program->batch == SCALED_TUPLE)
            status = scaled_tuple(self->program, a, &poll, &result);
        else if (self->program->batch == FILTERED_BYTES)
            status = filter_bytes(self->program, a[0], a[1], a[2], &poll, &result);
        else
            status = run_reduction(self->program, a[self->program->iterable], &poll, &result);
        if (!status)
            Py_RETURN_NOTIMPLEMENTED;
        if (status > 0)
            INCREMENT(entered_count);
        return result;
    }
    int count = self->locals + self->maxstack + 1;
    Slot small[48], *slots = count <= 48 ? small : PyMem_Malloc(count * sizeof(Slot));
    if (!slots)
        return PyErr_NoMemory();
    PyObject *result = NULL;
    Program *p = variant_for(self->program, self->nargs ? args[0] : NULL);
    for (int i = 0; i < self->nargs; i++) {
        PyObject *o = args[i];
        int ok = unbox(p, o, &slots[i]);
        if (ok < 0)
            goto done;
        if (!ok)
            goto fallback;
    }
    for (int i = self->nargs; i < self->locals; i++)
        slots[i] = (Slot){0, UINTPTR_MAX};
    if (!run_program(p, slots, slots + self->locals, &poll))
        goto fallback;
    result = box(p, slots[0]);
    if (result)
        INCREMENT(entered_count);
    goto done;
fallback:
    result = Py_NewRef(Py_NotImplemented);
done:
    if (slots != small)
        PyMem_Free(slots);
    return result;
}

static PyObject *invoke(PyObject *callable, PyObject *const *args,
                        size_t nargsf, PyObject *kwnames)
{
    return invoke_bound((Compiled *)callable, args, PyVectorcall_NARGS(nargsf),
                        kwnames, NULL);
}

static PyObject *with_defaults(PyObject *callable, PyObject *const *args,
                               Py_ssize_t n, PyObject *kwnames)
{
    if (n < 1)
        Py_RETURN_NOTIMPLEMENTED;
    return invoke_bound((Compiled *)callable, args + 1, n - 1, kwnames, args[0]);
}

static PyMethodDef compiled_methods[] = {
    {"_with_defaults", (PyCFunction)(void (*)(void))with_defaults,
     METH_FASTCALL | METH_KEYWORDS, NULL},
    {NULL}
};

static void destroy(Compiled *self)
{
    Py_XDECREF(self->keyword_index);
    free_program(self->program);
    PyObject_Del(self);
}
static PyTypeObject CompiledType = {
    PyVarObject_HEAD_INIT(NULL, 0).tp_name = "psyco._psyco.Compiled",
    .tp_basicsize = sizeof(Compiled), .tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_VECTORCALL,
    .tp_methods = compiled_methods,
    .tp_vectorcall_offset = offsetof(Compiled, vectorcall),
    .tp_dealloc = (destructor)destroy, .tp_call = PyVectorcall_Call};
static PyObject *compile_plan(PyObject *m, PyObject *args)
{
    PyCodeObject *code;
    PyObject *plan;
    if (!PyArg_ParseTuple(args, "O!O", &PyCode_Type, &code, &plan))
        return NULL;
    if (code->co_nlocals < 0 || code->co_stacksize < 0 || code->co_nlocals > 1024 ||
        code->co_stacksize > 1024 || code->co_argcount + code->co_kwonlyargcount > code->co_nlocals)
        Py_RETURN_NONE;
    Program *program = assemble(code, plan);
    if (!program) {
        if (PyErr_Occurred())
            return NULL;
        Py_RETURN_NONE;
    }
    Compiled *c = PyObject_New(Compiled, &CompiledType);
    if (!c) {
        free_program(program);
        return NULL;
    }
    c->vectorcall = invoke;
    c->keyword_index = NULL;
    c->program = program;
    c->nargs = code->co_argcount + code->co_kwonlyargcount;
    c->locals = code->co_nlocals;
    c->maxstack = code->co_stacksize;
    if (c->nargs <= PLAN_LIMIT && c->nargs > code->co_posonlyargcount &&
        program->batch != GROUPED_ROWS) {
#if PY_VERSION_HEX >= 0x030B0000
        PyObject *names = PyCode_GetVarnames(code);
#else
        PyObject *names = Py_NewRef(code->co_varnames);
#endif
        c->keyword_index = PyDict_New();
        if (!names || !c->keyword_index) {
            Py_XDECREF(names);
            Py_DECREF(c);
            return NULL;
        }
        for (int i = code->co_posonlyargcount; i < c->nargs; i++) {
            PyObject *name = PyTuple_GetItem(names, i);
            if (!name || !PyUnicode_CheckExact(name)) {
                Py_CLEAR(c->keyword_index);
                break;
            }
            PyObject *index = PyLong_FromLong(i);
            if (!index || PyDict_SetItem(c->keyword_index, name, index) < 0) {
                Py_XDECREF(index);
                Py_DECREF(names);
                Py_DECREF(c);
                return NULL;
            }
            Py_DECREF(index);
        }
        Py_DECREF(names);
        if (PyErr_Occurred()) {
            Py_DECREF(c);
            return NULL;
        }
    }
    INCREMENT(compiled_count);
    return (PyObject *)c;
}
static PyObject *stats(PyObject *m, PyObject *ignored)
{
    return Py_BuildValue("(KK)", COUNT(compiled_count), COUNT(entered_count));
}
static inline int skip_discovery(PyCodeObject *code)
{
    return code->co_flags & (CO_VARARGS | CO_VARKEYWORDS | CO_GENERATOR |
                          CO_COROUTINE | CO_ASYNC_GENERATOR);
}

/* Profile callbacks see every method, including those without a global.
 * Keep the lookup live so a later publication of an alias is visible. */
static PyObject *discovery_target(PyObject *module, PyObject *const *args,
                                  Py_ssize_t nargs)
{
    if (nargs != 2 || !PyDict_Check(args[0]) || !PyCode_Check(args[1])) {
        PyErr_SetString(PyExc_TypeError, "expected globals and code");
        return NULL;
    }
    PyCodeObject *code = (PyCodeObject *)args[1];
    if (skip_discovery(code))
        Py_RETURN_NONE;
    PyObject *fn;
#if PY_VERSION_HEX >= 0x030D0000
    if (PyDict_GetItemRef(args[0], code->co_name, &fn) < 0)
        return NULL;
#else
    fn = PyDict_GetItemWithError(args[0], code->co_name);
    if (!fn && PyErr_Occurred())
        return NULL;
    Py_XINCREF(fn);
#endif
    if (fn && PyFunction_Check(fn))
        return fn;
    Py_XDECREF(fn);
    Py_RETURN_NONE;
}

/* sys.setprofile also sends returns and C events. Only Python calls
 * participate in discovery. Keep the callback per module, not global. */
static PyObject *profile_event(PyObject *callback, PyObject *const *args,
                               Py_ssize_t nargs)
{
    if (nargs != 3 || !PyUnicode_Check(args[1])) {
        PyErr_SetString(PyExc_TypeError, "expected frame, event and argument");
        return NULL;
    }
#if PY_VERSION_HEX >= 0x030C0000
    /* Profile event names are short ASCII strings. Check storage and
     * length before reading the four bytes, without assuming interning. */
    if (!PyUnicode_IS_ASCII(args[1]) || PyUnicode_GET_LENGTH(args[1]) != 4 ||
        memcmp(PyUnicode_1BYTE_DATA(args[1]), "call", 4) != 0)
#else
    if (PyUnicode_CompareWithASCIIString(args[1], "call") != 0)
#endif
        Py_RETURN_NONE;
    /* A resume is reported as another call. Avoid entering Python for
     * code that cannot be specialized. Never cache the frame or code. */
    if (PyFrame_Check(args[0])) {
        PyCodeObject *code = PyFrame_GetCode((PyFrameObject *)args[0]);
        if (!code)
            return NULL;
        if (skip_discovery(code)) {
            Py_DECREF(code);
            Py_RETURN_NONE;
        }
#if PY_VERSION_HEX >= 0x030B0000 && !defined(Py_GIL_DISABLED)
        /* Only probe the active scope. The GIL protects the borrowed
         * scope reference until the identity check. Never cache misses. */
        if (PyTuple_CheckExact(callback)) {
            PyObject *fn = PyTuple_GET_ITEM(callback, 0);
            PyObject *ns = PyFrame_GetGlobals((PyFrameObject *)args[0]);
            if (!ns) {
                Py_DECREF(code);
                return NULL;
            }
            PyObject *scope = PyDict_GetItemWithError(PyFunction_GetGlobals(fn),
                                                     PyTuple_GET_ITEM(callback, 1));
            PyObject *result = NULL;
            if (scope && (scope == Py_None || scope == ns)) {
                PyObject *pair[] = {ns, (PyObject *)code};
                PyObject *target = discovery_target(NULL, pair, 2);
                if (target && target != Py_None) {
                    PyObject *argv[] = {ns, (PyObject *)code, target};
                    result = PyObject_Vectorcall(fn, argv, 3, NULL);
                    Py_DECREF(target);
                } else {
                    result = target;
                }
            } else if (!PyErr_Occurred()) {
                result = Py_NewRef(Py_None);
            }
            Py_DECREF(ns);
            Py_DECREF(code);
            return result;
        }
#endif
        Py_DECREF(code);

    }
    if (PyTuple_CheckExact(callback))
        Py_RETURN_NONE;
    return PyObject_CallOneArg(callback, args[0]);
}

static PyObject *profile_filter(PyObject *module, PyObject *callback)
{
    static PyMethodDef method = {
        "_discover", (PyCFunction)(void (*)(void))profile_event, METH_FASTCALL, NULL
    };
    if (!PyCallable_Check(callback)) {
        PyErr_SetString(PyExc_TypeError, "expected callback");
        return NULL;
    }
    return PyCFunction_New(&method, callback);
}

#if PY_VERSION_HEX >= 0x030B0000 && !defined(Py_GIL_DISABLED)
static PyObject *scoped_filter(PyObject *module, PyObject *fn)
{
    static PyMethodDef method = {
        "_discover", (PyCFunction)(void (*)(void))profile_event, METH_FASTCALL, NULL
    };
    if (!PyFunction_Check(fn)) {
        PyErr_SetString(PyExc_TypeError, "expected function");
        return NULL;
    }
    PyObject *state = Py_BuildValue("(Os)", fn, "_scope");
    if (!state)
        return NULL;
    PyObject *filter = PyCFunction_New(&method, state);
    Py_DECREF(state);
    return filter;
}
#endif

#if PY_VERSION_HEX >= 0x030C0000
/* Observe registration changes on every call, including empty tool names. */
static PyObject *monitor_active(PyObject *module, PyObject *const *args,
                                Py_ssize_t nargs)
{
    if (nargs != 3 || !PyCode_Check(args[1])) {
        PyErr_SetString(PyExc_TypeError, "expected monitoring, code and get_tool");
        return NULL;
    }
    PyObject *tool = args[2];
    int active = 0;
    for (int i = 0; i < 6; ++i) {
        PyObject *id = PyLong_FromLong(i);
        if (!id) {
            active = -1;
            break;
        }
        PyObject *name = PyObject_CallOneArg(tool, id);
        Py_DECREF(id);
        if (!name) {
            active = -1;
            break;
        }
        if (name == Py_None) {
            Py_DECREF(name);
            continue;
        }
        Py_DECREF(name);
        PyObject *events = PyObject_CallMethod(args[0], "get_events", "i", i);
        active = events ? PyObject_IsTrue(events) : -1;
        Py_XDECREF(events);
        if (!active) {
            events = PyObject_CallMethod(args[0], "get_local_events", "iO", i, args[1]);
            active = events ? PyObject_IsTrue(events) : -1;
            Py_XDECREF(events);
        }
        if (active)
            break;
    }
    return active < 0 ? NULL : PyBool_FromLong(active);
}
#endif

static PyMethodDef methods[] = {
#if PY_VERSION_HEX >= 0x030C0000
    {"_monitor_active", (PyCFunction)(void (*)(void))monitor_active, METH_FASTCALL, NULL},
#endif
#if PY_VERSION_HEX >= 0x030B0000 && !defined(Py_GIL_DISABLED)
                                {"_scoped_filter", scoped_filter, METH_O, NULL},
#endif
                                {"_profile_filter", profile_filter, METH_O, NULL},
                                {"_discovery_target", (PyCFunction)(void (*)(void))discovery_target, METH_FASTCALL, NULL},
                                {"_copy_function", copy_function, METH_VARARGS, NULL},
                                {"_compile", compile_plan, METH_VARARGS, NULL},
                                {"native_stats", stats, METH_NOARGS, NULL},
                                {"cpu_features", simd_info, METH_VARARGS,
                                 "Return usable dispatch features and kernels for an input length."},
                                {NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_psyco", NULL, -1, methods};
PyMODINIT_FUNC PyInit__psyco(void)
{
    pthread_once(&simd_once, init_simd);
    if (PyType_Ready(&CompiledType) < 0)
        return NULL;
    PyObject *m = PyModule_Create(&module);
    if (!m)
        return NULL;
    if (PyModule_AddObjectRef(m, "_Compiled", (PyObject *)&CompiledType) < 0) {
        Py_DECREF(m);
        return NULL;
    }
    if (PyModule_AddStringConstant(m, "PROCESSOR", PSYCO_CPU) < 0) {
        Py_DECREF(m);
        return NULL;
    }
#ifdef Py_GIL_DISABLED
    PyUnstable_Module_SetGIL(m, Py_MOD_GIL_NOT_USED);
#endif
    return m;
}
