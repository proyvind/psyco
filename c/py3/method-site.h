/* Compile an entry-position LOAD_FAST + LOAD_ATTR(method). Leave the original
 * Python frame in charge of argument evaluation, CALL, and exception handling. */
#include <opcode.h>
#include "internal/pycore_code.h"

typedef struct {
    unsigned int type_version, keys_version;
    PyObject *method;  /* Borrowed from the MRO, only used under both guards. */
} MethodTarget;

typedef struct {
    int local, borrowed, name;
    unsigned int next;
    MethodTarget targets[FIELD_CACHE_SIZE];
} MethodSite;

/* 3.15 RESUME owns one inline cache word. Check the canonical instruction
 * stream and derive the resume offset here, independent of the Python plan. */
enum { METHOD_RESUME = 4 + INLINE_CACHE_ENTRIES_LOAD_ATTR };

static MethodSite *compile_method_site(PyCodeObject *code)
{
    if (code->co_stacksize < 2)
        return NULL;
    PyObject *bytes = PyCode_GetCode(code);
    if (!bytes)
        return NULL;
    const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(bytes);
    int matches = PyBytes_GET_SIZE(bytes) >= 2 * (METHOD_RESUME + 1) &&
                  b[0] == RESUME && b[1] == 0 && b[2] == CACHE &&
                  (b[4] == LOAD_FAST_BORROW || b[4] == LOAD_FAST) &&
                  b[5] < code->co_argcount + code->co_kwonlyargcount &&
                  b[6] == LOAD_ATTR && (b[7] & 1) && (b[7] >> 1) < PyTuple_GET_SIZE(code->co_names);
    MethodSite *site = NULL;
    if (matches) {
        site = PyMem_Calloc(1, sizeof(*site));
        if (!site)
            PyErr_NoMemory();
        else {
            site->local = b[5];
            site->borrowed = b[4] == LOAD_FAST_BORROW;
            site->name = b[7] >> 1;
        }
    }
    Py_DECREF(bytes);
    return site;
}

static int prepare_method_call(MethodSite *site, PyCodeObject *code, _PyInterpreterFrame *frame)
{
    _PyStackRef receiver = frame->localsplus[site->local];
    if (PyStackRef_IsNullOrInt(receiver) || frame->stackpointer != _PyFrame_Stackbase(frame))
        return 0;
    PyObject *owner = PyStackRef_AsPyObjectBorrow(receiver);
    PyTypeObject *type = Py_TYPE(owner);
    if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) ||
        !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) || !_PyObject_InlineValues(owner)->valid)
        return 0;
    PyDictKeysObject *keys = ((PyHeapTypeObject *)type)->ht_cached_keys;
    PyObject *method = NULL;
    if (type->tp_version_tag && keys->dk_version) {
        for (int i = 0; i < FIELD_CACHE_SIZE; i++) {
            MethodTarget *target = &site->targets[i];
            if (target->type_version == type->tp_version_tag && target->keys_version == keys->dk_version) {
                method = target->method;
                break;
            }
        }
    }
    if (!method) {
        if (type->tp_getattro != PyObject_GenericGetAttr)
            return 0;
        PyObject *name = PyTuple_GET_ITEM(code->co_names, site->name);
        unsigned int keys_version = 0, type_version = 0;
        if (!PyUnicode_CheckExact(name) ||
            _PyDictKeys_StringLookupAndVersion(keys, name, &keys_version) != DKIX_EMPTY || !keys_version)
            return 0;
        method = _PyType_LookupRefAndVersion(type, name, &type_version);
        if (!method || !PyFunction_Check(method) || !type_version) {
            Py_XDECREF(method);
            return 0;
        }
        site->targets[site->next++ % FIELD_CACHE_SIZE] = (MethodTarget){type_version, keys_version, method};
        Py_DECREF(method);  /* The class still owns it. */
    }
    _PyFrame_StackPush(frame, PyStackRef_FromPyObjectNew(method));
    _PyStackRef self;
    if (site->borrowed)
        self = PyStackRef_Borrow(receiver);
    else
        self = PyStackRef_DUP(receiver);
    _PyFrame_StackPush(frame, self);
    frame->instr_ptr = _PyCode_CODE(code) + METHOD_RESUME;
    return 1;
}
