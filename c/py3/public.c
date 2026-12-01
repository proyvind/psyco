/* Public-API adapter for CPython 3.10-3.14 and free-threaded 3.15. The native backends and
 * checked control-flow graph are shared with the 3.15 frame evaluator. */
#include <Python.h>
#if PY_VERSION_HEX < 0x030B0000
#include <code.h>
#endif
#include "native.h"
#include "function.h"

typedef struct {
    PyObject_HEAD Program *program;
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

static PyObject *invoke(Compiled *self, PyObject *args, PyObject *kwargs)
{
    if (PyTuple_GET_SIZE(args) != self->nargs + (self->program->batch == GROUPED_ROWS ? 2 : 0) || (kwargs && PyDict_Size(kwargs)))
        return Py_NewRef(Py_NotImplemented);
    uintptr_t events = 0;
    /* On releases without direct access to the evaluator's pending-event
     * word, bound speculative work before replaying in CPython. */
    PollState poll = {&events, 65536};
    if (self->program->batch || self->program->reduction) {
        PyObject *result = NULL;
        PyObject **a = PySequence_Fast_ITEMS(args);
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
    Program *p = variant_for(self->program, self->nargs ? PyTuple_GET_ITEM(args, 0) : NULL);
    for (int i = 0; i < self->nargs; i++) {
        PyObject *o = PyTuple_GET_ITEM(args, i);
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

static void destroy(Compiled *self)
{
    free_program(self->program);
    PyObject_Del(self);
}
static PyTypeObject CompiledType = {
    PyVarObject_HEAD_INIT(NULL, 0).tp_name = "psyco._psyco.Compiled",
    .tp_basicsize = sizeof(Compiled), .tp_flags = Py_TPFLAGS_DEFAULT,
    .tp_dealloc = (destructor)destroy, .tp_call = (ternaryfunc)invoke};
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
    c->program = program;
    c->nargs = code->co_argcount + code->co_kwonlyargcount;
    c->locals = code->co_nlocals;
    c->maxstack = code->co_stacksize;
    INCREMENT(compiled_count);
    return (PyObject *)c;
}
static PyObject *stats(PyObject *m, PyObject *ignored)
{
    return Py_BuildValue("(KK)", COUNT(compiled_count), COUNT(entered_count));
}
static PyMethodDef methods[] = {{"_copy_function", copy_function, METH_VARARGS, NULL},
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
    if (PyModule_AddStringConstant(m, "PROCESSOR", PSYCO_CPU) < 0) {
        Py_DECREF(m);
        return NULL;
    }
#ifdef Py_GIL_DISABLED
    PyUnstable_Module_SetGIL(m, Py_MOD_GIL_NOT_USED);
#endif
    return m;
}
