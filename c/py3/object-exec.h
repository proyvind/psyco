#include "internal/pycore_long.h"
/* These operations use the interpreter's real locals and stack. On a guard
 * miss the default evaluator resumes at the current instruction, so writes
 * and calls from earlier blocks are never repeated. */

static PyObject *object_global(ObjectSite *site, _PyInterpreterFrame *f, PyObject *name)
{
    PyObject *globals = f->f_globals;
    if (!PyDict_CheckExact(globals) || !PyUnicode_CheckExact(name))
        return NULL;
    PyDictObject *d = (PyDictObject *)globals;
    if (d->ma_values || !DK_IS_UNICODE(d->ma_keys))
        return NULL;
    if (!site->global.version || site->global.version != d->ma_keys->dk_version) {
        uint32_t version = 0;
        site->global.index = _PyDictKeys_StringLookupAndVersion(d->ma_keys, name, &version);
        site->global.version = version;
    }
    if (site->global.index >= 0)
        return DK_UNICODE_ENTRIES(d->ma_keys)[site->global.index].me_value;
    if (site->global.index != DKIX_EMPTY || !PyDict_CheckExact(f->f_builtins) ||
        !DK_IS_UNICODE(((PyDictObject *)f->f_builtins)->ma_keys))
        return NULL;
    PyObject *value = PyDict_GetItemWithError(f->f_builtins, name);
    return site->global.marker && value == Py_False ? Py_True : value;
}

static PyObject **object_field(ObjectSite *site, PyObject *obj, PyObject *name, int write)
{
    PyTypeObject *type = Py_TYPE(obj);
    Py_ssize_t index = -1;
    unsigned version = type->tp_version_tag;
    if (version) {
        for (unsigned i = 0; i < 4; i++) {
            if (site->layouts[i].version == version) {
                index = site->layouts[i].index;
                break;
            }
        }
    }
    if (index < 0) {
        if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) ||
            !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) ||
            (write ? type->tp_setattro != PyObject_GenericSetAttr
                   : type->tp_getattro != PyObject_GenericGetAttr))
            return NULL;
        version = 0;
        PyObject *descr = _PyType_LookupRefAndVersion(type, name, &version);
        if (descr || !version) {
            Py_XDECREF(descr);
            return NULL;
        }
        Py_ssize_t i = _PyDictKeys_StringLookupSplit(((PyHeapTypeObject *)type)->ht_cached_keys, name);
        if (i < 0)
            return NULL;
        index = i;
        site->layouts[site->next_layout++ % 4] = (ObjectLayout){version, 0, i, NULL};
    }
    PyDictValues *v = _PyObject_InlineValues(obj);
    if (!v->valid || index >= v->capacity || (write && _PyObject_GetManagedDict(obj)))
        return NULL;
    return &v->values[index];
}

static PyObject *object_method(ObjectSite *site, PyObject *obj, PyObject *name)
{
    PyTypeObject *type = Py_TYPE(obj);
    if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) ||
        !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) || !_PyObject_InlineValues(obj)->valid)
        return NULL;
    PyDictKeysObject *keys = ((PyHeapTypeObject *)type)->ht_cached_keys;
    unsigned int tv_now = type->tp_version_tag, kv_now = keys->dk_version;
    if (tv_now && kv_now) {
        for (unsigned i = 0; i < 4; i++) {
            ObjectLayout *layout = &site->layouts[i];
            if (layout->version == tv_now && layout->keys == kv_now)
                return layout->target;
        }
    }
    uint32_t kv = 0, tv = 0;
    if (type->tp_getattro != PyObject_GenericGetAttr ||
        _PyDictKeys_StringLookupAndVersion(keys, name, &kv) != DKIX_EMPTY || !kv)
        return NULL;
    PyObject *method = _PyType_LookupRefAndVersion(type, name, &tv);
    if (!method || !PyFunction_Check(method) || !tv) {
        Py_XDECREF(method);
        return NULL;
    }
    site->layouts[site->next_layout++ % 4] = (ObjectLayout){tv, kv, 0, method};
    Py_DECREF(method);
    return method;
}

static PyObject *object_binary(int arg, PyObject *a, PyObject *b)
{
    if (arg == NB_SUBSCR && PyList_CheckExact(a) && PyLong_CheckExact(b) &&
        PyUnstable_Long_IsCompact((PyLongObject *)b)) {
        Py_ssize_t i = PyUnstable_Long_CompactValue((PyLongObject *)b);
        if (i < 0)
            i += PyList_GET_SIZE(a);
        if (i < 0 || i >= PyList_GET_SIZE(a))
            return NULL;
        return Py_NewRef(PyList_GET_ITEM(a, i));
    }
    if (!PyLong_CheckExact(a) || !PyLong_CheckExact(b)) {
        if (arg == NB_MULTIPLY && PyList_CheckExact(a) && PyLong_CheckExact(b))
            return PyNumber_Multiply(a, b);
        return NULL;
    }
    if (PyUnstable_Long_IsCompact((PyLongObject *)a) && PyUnstable_Long_IsCompact((PyLongObject *)b)) {
        Py_ssize_t x = PyUnstable_Long_CompactValue((PyLongObject *)a);
        Py_ssize_t y = PyUnstable_Long_CompactValue((PyLongObject *)b);
        /* Compact integers have at most PyLong_SHIFT value bits. */
        switch (arg) {
        case NB_ADD:
        case NB_INPLACE_ADD:
            return PyLong_FromSsize_t(x + y);
        case NB_SUBTRACT:
        case NB_INPLACE_SUBTRACT:
            return PyLong_FromSsize_t(x - y);
        case NB_AND:
            return PyLong_FromSsize_t(x & y);
        case NB_XOR:
            return PyLong_FromSsize_t(x ^ y);
        case NB_FLOOR_DIVIDE:
        case NB_INPLACE_FLOOR_DIVIDE:
            if (y == 2 && x >= 0)
                return PyLong_FromSsize_t(x >> 1);
            break;
        }
    }
    switch (arg) {
    case NB_ADD:
    case NB_INPLACE_ADD:
        return PyNumber_Add(a, b);
    case NB_SUBTRACT:
    case NB_INPLACE_SUBTRACT:
        return PyNumber_Subtract(a, b);
    case NB_MULTIPLY:
        return PyNumber_Multiply(a, b);
    case NB_AND:
        return PyNumber_And(a, b);
    case NB_XOR:
        return PyNumber_Xor(a, b);
    case NB_FLOOR_DIVIDE:
    case NB_INPLACE_FLOOR_DIVIDE:
        return PyNumber_FloorDivide(a, b);
    default:
        return NULL;
    }
}

static inline CodeState *object_callee(State *state, PyThreadState *ts, ObjectSite *site,
                                       PyFunctionObject *fn, PyCodeObject *child, int nargs)
{
    if (fn->vectorcall != _PyFunction_Vectorcall || nargs != child->co_argcount ||
        child->co_kwonlyargcount || child->co_flags & (CO_VARARGS | CO_VARKEYWORDS) ||
        (child->_co_monitoring && monitored(ts, child)))
        return NULL;
    CodeState *cs = NULL;
    if (site->call.version && site->call.version == child->co_version) {
        cs = site->call.state;
    } else {
        if (PyUnstable_Code_GetExtra((PyObject *)child, state->index, (void **)&cs) < 0 || !cs)
            return NULL;
        site->call.version = child->co_version;
        site->call.state = cs;
    }
    return cs->selected >= 0 && (cs->selected || state->threshold) ? cs : NULL;
}

static int run_objects(State *, ObjectPlan *, PyThreadState *, _PyInterpreterFrame *, PyCodeObject *,
                       PyObject **);

static PyObject *object_call(State *state, PyThreadState *ts, _PyInterpreterFrame *caller, ObjectSite *site,
                             _PyStackRef *start, int argc)
{
    int skip = PyStackRef_IsNull(start[1]);
    int n = argc + 1 - skip;
    _PyStackRef *args = start + 1 + skip;
    PyObject *callable = PyStackRef_AsPyObjectBorrow(start[0]);
    if (PyFunction_Check(callable) && ts->py_recursion_remaining > 1) {
        PyFunctionObject *fn = (PyFunctionObject *)callable;
        PyCodeObject *code = (PyCodeObject *)fn->func_code;
        CodeState *cs = object_callee(state, ts, site, fn, code, n);
        PyObject *result = NULL;
        if (cs && cs->fields) {
            result = run_fields(cs->fields, fn->func_globals, args);
            if (result) {
                state->entered++;
                return result;
            }
            if (PyErr_Occurred())
                return NULL;
        } else if (cs && cs->objects && _PyThreadState_HasStackSpace(ts, code->co_framesize)) {
            _PyInterpreterFrame *frame =
                _PyFrame_PushUnchecked(ts, PyStackRef_FromPyObjectNew(callable), n, caller);
            for (int i = 0; i < n; i++)
                frame->localsplus[i] = PyStackRef_FromPyObjectNew(PyStackRef_AsPyObjectBorrow(args[i]));
            int done = run_objects(state, cs->objects, ts, frame, code, &result);
            if (done <= 0)
                return _PyEval_EvalFrameDefault(ts, frame, done < 0);
            state->entered++;
            _PyEval_FrameClearAndPop(ts, frame);
            return result;
        }
    }
    /* The decoder limits CALL to 12 explicit arguments, plus self and the
     * writable slot immediately preceding the vectorcall argument array. */
    PyObject *vector[14];
    for (int i = 0; i < n; i++)
        vector[i + 1] = PyStackRef_AsPyObjectBorrow(args[i]);
    return PyObject_Vectorcall(callable, vector + 1, n | PY_VECTORCALL_ARGUMENTS_OFFSET, NULL);
}

/* Positive for a completed return, zero for a side exit, negative for a
 * Python exception. The caller resumes with throwflag for the latter. */
static int run_objects(State *state, ObjectPlan *p, PyThreadState *ts, _PyInterpreterFrame *f,
                       PyCodeObject *code, PyObject **result)
{
#define OBJECT_TARGET(name) [name] = &&handle_##name
    static const void *const handlers[] = {
        OBJECT_TARGET(LOAD_FAST_BORROW_LOAD_FAST_BORROW),
        OBJECT_TARGET(WALK_FIELD),
        OBJECT_TARGET(SET_LOCAL_FIELD),
        OBJECT_TARGET(SET_CONSTANT_FIELD),
        OBJECT_TARGET(CHECK_INSTANCE),
        OBJECT_TARGET(LOCAL_COPY),
        OBJECT_TARGET(LOCAL_NONE_BRANCH),
        OBJECT_TARGET(GLOBAL_BOOL_BRANCH),
        OBJECT_TARGET(LOCAL_FIELD),
        OBJECT_TARGET(LOCAL_FIELD_STORE),
        OBJECT_TARGET(LOCAL_FIELD_NONE_BRANCH),
        OBJECT_TARGET(LOCAL_CALL0),
        OBJECT_TARGET(LOCAL_METHOD),
        OBJECT_TARGET(LOAD_FAST_BORROW),
        OBJECT_TARGET(LOAD_FAST),
        OBJECT_TARGET(STORE_FAST),
        OBJECT_TARGET(LOAD_CONST),
        OBJECT_TARGET(LOAD_COMMON_CONSTANT),
        OBJECT_TARGET(LOAD_SMALL_INT),
        OBJECT_TARGET(LOAD_GLOBAL),
        OBJECT_TARGET(LOAD_ATTR),
        OBJECT_TARGET(STORE_ATTR),
        OBJECT_TARGET(CALL),
        OBJECT_TARGET(COPY),
        OBJECT_TARGET(SWAP),
        OBJECT_TARGET(TO_BOOL),
        OBJECT_TARGET(UNARY_NOT),
        OBJECT_TARGET(POP_JUMP_IF_FALSE),
        OBJECT_TARGET(POP_JUMP_IF_TRUE),
        OBJECT_TARGET(POP_JUMP_IF_NONE),
        OBJECT_TARGET(POP_JUMP_IF_NOT_NONE),
        OBJECT_TARGET(JUMP_BACKWARD),
        OBJECT_TARGET(JUMP_FORWARD),
        OBJECT_TARGET(COMPARE_OP),
        OBJECT_TARGET(BINARY_OP),
        OBJECT_TARGET(BUILD_LIST),
        OBJECT_TARGET(STORE_SUBSCR),
        OBJECT_TARGET(GET_ITER),
        OBJECT_TARGET(FOR_ITER),
        OBJECT_TARGET(POP_ITER),
        OBJECT_TARGET(POP_TOP),
        OBJECT_TARGET(NOP),
        OBJECT_TARGET(NOT_TAKEN),
        OBJECT_TARGET(RETURN_VALUE),
    };
#undef OBJECT_TARGET
    if (!p->ops[0].handler) {
        for (unsigned i = 0; i < p->count; i++) {
            unsigned opcode = p->ops[i].op;
            const void *handler = opcode < sizeof(handlers) / sizeof(handlers[0]) ? handlers[opcode] : NULL;
            p->ops[i].handler = handler ? handler : &&handle_unimplemented;
        }
    }
    _PyInterpreterFrame *parent = ts->current_frame, *previous = f->previous;
    _PyStackRef *base = _PyFrame_Stackbase(f), *sp = f->stackpointer;
    if (sp != base ||
        _Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != code->_co_instrumentation_version ||
        _Py_EnterRecursiveCallTstate(ts, " while calling a Python object")) {
        return PyErr_Occurred() ? -1 : 0;
    }
    ts->py_recursion_remaining--;
    f->previous = parent;
    ts->current_frame = f;
    /* Monitoring can instrument an executing code object in place. Compare
     * against the entry version even if both interpreter counters then move. */
    const uintptr_t entry_version = code->_co_instrumentation_version;
    ObjectOp *op = p->ops + 1;
    int status = 0, entry_method = 0;
    _Py_CODEUNIT *bytecode = _PyCode_CODE(code);
#define OBJ(ref) PyStackRef_AsPyObjectBorrow(ref)
#define OP_PUSH(obj) (*sp++ = PyStackRef_FromPyObjectNew(obj))
#define CLOSE(ref) PyStackRef_CLOSE(ref)
    for (;;) {
        int arg = op->arg;
        f->instr_ptr = bytecode + op->offset;
        f->stackpointer = sp;
        if (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != entry_version || f->frame_obj)
            break;
        PyObject *value = NULL;
        _PyStackRef a, b;
        goto * op->handler;
    /* A plan is a direct-threaded sequence of native handlers. Normal
     * fallthrough and prelinked branches both enter the next handler. */
    handle_WALK_FIELD:
        {
            _PyStackRef *cursor_local = &f->localsplus[arg];
            a = *cursor_local;
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            PyObject *cursor = OBJ(a);
            if (cursor == Py_None) {
                op = p->ops + op[1].target;
                continue;
            }
            _PyStackRef *prev_local = &f->localsplus[op[4].arg];
            b = *prev_local;
            PyObject *prev = PyStackRef_IsNullOrInt(b) ? NULL : OBJ(b);
            /* Intermediate nodes stay reachable through the original cursor.
             * Releasing either original local must not invoke a finalizer. */
            int refs = 1 + (prev == cursor);
            if (Py_REFCNT(cursor) <= refs || (prev && Py_REFCNT(prev) <= refs))
                goto leave;
            ObjectOp *load = op + 6;
            PyObject **slot = object_field(p->sites + load->site, cursor,
                                           PyTuple_GET_ITEM(code->co_names, load->arg >> 1), 0);
            if (!slot || !*slot)
                goto leave;
            PyTypeObject *type = Py_TYPE(cursor);
            Py_ssize_t index = slot - _PyObject_InlineValues(cursor)->values;
            for (int step = 0; step < 64 && Py_TYPE(cursor) == type; step++) {
                PyDictValues *v = _PyObject_InlineValues(cursor);
                if (!v->valid || index >= v->capacity || !v->values[index])
                    break;
                prev = cursor;
                cursor = v->values[index];
            }
            *prev_local = PyStackRef_FromPyObjectNew(prev);
            *cursor_local = PyStackRef_FromPyObjectNew(cursor);
            PyStackRef_XCLOSE(b);
            CLOSE(a);
            if (cursor == Py_None)
                op = p->ops + op[1].target;
            continue; /* Poll and revalidate on a long or heterogeneous chain. */
        }
    handle_SET_LOCAL_FIELD:
    handle_SET_CONSTANT_FIELD:
        {
            ObjectOp *store;
            if (op->op == SET_LOCAL_FIELD) {
                store = op + 1;
                a = f->localsplus[arg & 15];
                b = f->localsplus[arg >> 4];
                if (PyStackRef_IsNullOrInt(b))
                    goto leave;
                value = OBJ(b);
            } else {
                store = op + 2;
                a = f->localsplus[op[1].arg];
                if (op->target == LOAD_COMMON_CONSTANT)
                    value = ts->interp->common_consts[arg];
                else if (op->target == LOAD_CONST)
                    value = PyTuple_GET_ITEM(code->co_consts, arg);
                else
                    value = _PyLong_FromUnsignedChar((unsigned char)arg);
            }
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            PyObject **slot = object_field(p->sites + store->site, OBJ(a),
                                           PyTuple_GET_ITEM(code->co_names, store->arg), 1);
            if (!slot)
                goto leave;
            PyObject *old = *slot;
            if (!old) {
                PyDictValues *v = _PyObject_InlineValues(OBJ(a));
                _PyDictValues_AddToInsertionOrder(v, slot - v->values);
            }
            *slot = Py_NewRef(value);
            op = store;
            f->instr_ptr = bytecode + op->offset;
            Py_XDECREF(old);
            goto next;
        }
    handle_CHECK_INSTANCE:
        {
            PyObject *fn =
                object_global(p->sites + op->site, f, PyTuple_GET_ITEM(code->co_names, arg >> 1));
            if (!fn || fn != state->isinstance_builtin)
                goto leave;
            a = f->localsplus[op[1].arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            PyObject *type =
                object_global(p->sites + op[2].site, f, PyTuple_GET_ITEM(code->co_names, op[2].arg >> 1));
            if (type != (PyObject *)Py_TYPE(OBJ(a)))
                goto leave;
            op = p->ops + op[5].target;
            continue;
        }
    handle_LOCAL_COPY:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        b = PyStackRef_DUP(a);
        op++;
        a = f->localsplus[op->arg];
        f->localsplus[op->arg] = b;
        f->instr_ptr = bytecode + op->offset;
        PyStackRef_XCLOSE(a);
        goto next;
    handle_LOCAL_NONE_BRANCH:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        op++;
        op = (OBJ(a) == Py_None) == (op->op == POP_JUMP_IF_NONE) ? p->ops + op->target : op + 1;
        continue;
    handle_GLOBAL_BOOL_BRANCH:
        value = object_global(p->sites + op->site, f, PyTuple_GET_ITEM(code->co_names, arg >> 1));
        if (value != Py_True && value != Py_False)
            goto leave;
        op += 2;
        op = (value == Py_True) == (op->op == POP_JUMP_IF_TRUE) ? p->ops + op->target : op + 1;
        continue;
    handle_LOCAL_FIELD:
    handle_LOCAL_FIELD_STORE:
    handle_LOCAL_FIELD_NONE_BRANCH:
        {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            ObjectOp *load = op + 1;
            PyObject **slot = object_field(p->sites + load->site, OBJ(a),
                                           PyTuple_GET_ITEM(code->co_names, load->arg >> 1), 0);
            if (!slot || !*slot)
                goto leave;
            value = *slot;
            if (op->op == LOCAL_FIELD_NONE_BRANCH) {
                op += 2;
                op = (value == Py_None) == (op->op == POP_JUMP_IF_NONE) ? p->ops + op->target : op + 1;
                continue;
            }
            if (op->op == LOCAL_FIELD_STORE) {
                op += 2;
                b = f->localsplus[op->arg];
                f->localsplus[op->arg] = PyStackRef_FromPyObjectNew(value);
                f->instr_ptr = bytecode + op->offset;
                PyStackRef_XCLOSE(b);
            } else {
                OP_PUSH(value);
                op++;
            }
            goto next;
        }
    handle_LOCAL_CALL0:
    handle_LOCAL_METHOD:
        {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            ObjectOp *load = op + 1;
            PyObject *method = object_method(p->sites + load->site, OBJ(a),
                                             PyTuple_GET_ITEM(code->co_names, load->arg >> 1));
            if (!method) {
                *sp++ = PyStackRef_Borrow(a);
                goto next; /* resume with ordinary LOAD_ATTR */
            }
            if (op == p->ops + 1)
                entry_method = 1;
            if (op->op == LOCAL_CALL0 && ts->py_recursion_remaining > 1) {
                PyFunctionObject *fn = (PyFunctionObject *)method;
                CodeState *cs =
                    object_callee(state, ts, p->sites + op[2].site, fn, (PyCodeObject *)fn->func_code, 1);
                if (cs && cs->fields) {
                    value = run_fields(cs->fields, fn->func_globals, &a);
                    if (value) {
                        state->entered++;
                        op += 3;
                        if (op->op == TO_BOOL && (value == Py_True || value == Py_False) &&
                            (op[1].op == POP_JUMP_IF_TRUE || op[1].op == POP_JUMP_IF_FALSE)) {
                            op++;
                            op = (value == Py_True) == (op->op == POP_JUMP_IF_TRUE) ? p->ops + op->target
                                                                                    : op + 1;
                            Py_DECREF(value);
                        } else {
                            *sp++ = PyStackRef_FromPyObjectSteal(value);
                        }
                        continue;
                    }
                    if (PyErr_Occurred())
                        goto leave;
                }
            }
            OP_PUSH(method);
            *sp++ = PyStackRef_Borrow(a);
            op++;
            goto next;
        }
    handle_LOAD_FAST_BORROW:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        *sp++ = PyStackRef_Borrow(a);
        goto next;
    handle_LOAD_FAST:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        *sp++ = PyStackRef_DUP(a);
        goto next;
    handle_LOAD_FAST_BORROW_LOAD_FAST_BORROW:
        a = f->localsplus[arg >> 4];
        b = f->localsplus[arg & 15];
        if (PyStackRef_IsNullOrInt(a) || PyStackRef_IsNullOrInt(b))
            goto leave;
        *sp++ = PyStackRef_Borrow(a);
        *sp++ = PyStackRef_Borrow(b);
        goto next;
    handle_STORE_FAST:
        a = f->localsplus[arg];
        f->localsplus[arg] = *--sp;
        f->stackpointer = sp;
        PyStackRef_XCLOSE(a);
        goto next;
    handle_LOAD_CONST:
        OP_PUSH(PyTuple_GET_ITEM(code->co_consts, arg));
        goto next;
    handle_LOAD_COMMON_CONSTANT:
        OP_PUSH(ts->interp->common_consts[arg]);
        goto next;
    handle_LOAD_SMALL_INT:
        OP_PUSH(_PyLong_FromUnsignedChar((unsigned char)arg));
        goto next;
    handle_LOAD_GLOBAL:
        value = object_global(p->sites + op->site, f, PyTuple_GET_ITEM(code->co_names, arg >> 1));
        if (!value)
            goto leave;
        OP_PUSH(value);
        if (arg & 1)
            *sp++ = PyStackRef_NULL;
        goto next;
    handle_LOAD_ATTR:
        {
            a = sp[-1];
            PyObject *name = PyTuple_GET_ITEM(code->co_names, arg >> 1);
            if (arg & 1) {
                value = object_method(p->sites + op->site, OBJ(a), name);
                if (value) {
                    sp[-1] = PyStackRef_FromPyObjectNew(value);
                    *sp++ = a;
                } else {
                    int method = _PyObject_GetMethod(OBJ(a), name, &value);
                    if (!value)
                        goto leave;
                    sp[-1] = PyStackRef_FromPyObjectSteal(value);
                    *sp++ = method ? a : PyStackRef_NULL;
                    if (!method)
                        CLOSE(a);
                }
            } else {
                PyObject **slot = object_field(p->sites + op->site, OBJ(a), name, 0);
                if (!slot || !*slot)
                    goto leave;
                sp[-1] = PyStackRef_FromPyObjectNew(*slot);
                CLOSE(a);
            }
            goto next;
        }
    handle_STORE_ATTR:
        {
            a = sp[-1];
            b = sp[-2];
            PyObject **slot =
                object_field(p->sites + op->site, OBJ(a), PyTuple_GET_ITEM(code->co_names, arg), 1);
            if (!slot)
                goto leave;
            PyObject *old = *slot;
            if (!old)
                _PyDictValues_AddToInsertionOrder(_PyObject_InlineValues(OBJ(a)),
                                                  slot - _PyObject_InlineValues(OBJ(a))->values);
            *slot = PyStackRef_AsPyObjectSteal(b);
            sp -= 2;
            f->stackpointer = sp;
            Py_XDECREF(old);
            CLOSE(a);
            goto next;
        }
    handle_CALL:
        {
            _PyStackRef *start = sp - arg - 2;
            value = object_call(state, ts, f, p->sites + op->site, start, arg);
            sp = start;
            /* CPython keeps the operands alive for the duration of vectorcall. */
            f->stackpointer = sp;
            for (int i = arg + 1; i >= 0; i--)
                PyStackRef_XCLOSE(start[i]);
            if (!value)
                goto leave;
            *sp++ = PyStackRef_FromPyObjectSteal(value);
            goto next;
        }
    handle_COPY:
        *sp = PyStackRef_DUP(sp[-arg]);
        sp++;
        goto next;
    handle_SWAP:
        a = sp[-1];
        sp[-1] = sp[-arg];
        sp[-arg] = a;
        goto next;
    handle_TO_BOOL:
    handle_UNARY_NOT:
        a = sp[-1];
        if (OBJ(a) != Py_True && OBJ(a) != Py_False)
            goto leave;
        if (op->op == UNARY_NOT)
            sp[-1] = OBJ(a) == Py_True ? PyStackRef_False : PyStackRef_True;
        goto next;
    handle_POP_JUMP_IF_FALSE:
    handle_POP_JUMP_IF_TRUE:
        a = sp[-1];
        if (OBJ(a) != Py_True && OBJ(a) != Py_False)
            goto leave;
        sp--;
        if ((OBJ(a) == Py_True) == (op->op == POP_JUMP_IF_TRUE)) {
            op = p->ops + op->target;
            continue;
        }
        goto next;
    handle_POP_JUMP_IF_NONE:
    handle_POP_JUMP_IF_NOT_NONE:
        {
            a = *--sp;
            int jump = (OBJ(a) == Py_None) == (op->op == POP_JUMP_IF_NONE);
            f->stackpointer = sp;
            CLOSE(a);
            if (jump) {
                op = p->ops + op->target;
                continue;
            }
            goto next;
        }
    handle_JUMP_BACKWARD:
    handle_JUMP_FORWARD:
        op = p->ops + op->target;
        continue;
    handle_COMPARE_OP:
        a = sp[-2];
        b = sp[-1];
        if (!PyLong_CheckExact(OBJ(a)) || !PyLong_CheckExact(OBJ(b)))
            goto leave;
        if (PyUnstable_Long_IsCompact((PyLongObject *)OBJ(a)) &&
            PyUnstable_Long_IsCompact((PyLongObject *)OBJ(b))) {
            Py_ssize_t x = PyUnstable_Long_CompactValue((PyLongObject *)OBJ(a));
            Py_ssize_t y = PyUnstable_Long_CompactValue((PyLongObject *)OBJ(b));
            static const unsigned char masks[] = {2, 10, 8, 6, 4, 12};
            int truth = masks[arg >> 5] & (x < y ? 2 : x > y ? 4 : 8);
            ObjectOp *branch = op + 1;
            if (branch->op == POP_JUMP_IF_TRUE || branch->op == POP_JUMP_IF_FALSE) {
                sp -= 2;
                f->stackpointer = sp;
                CLOSE(b);
                CLOSE(a);
                op = (!!truth == (branch->op == POP_JUMP_IF_TRUE)) ? p->ops + branch->target : branch + 1;
                continue;
            }
            value = PyBool_FromLong(truth);
        } else {
            value = PyObject_RichCompare(OBJ(a), OBJ(b), arg >> 5);
        }
        goto binary_result;
    handle_BINARY_OP:
        a = sp[-2];
        b = sp[-1];
        value = object_binary(arg, OBJ(a), OBJ(b));
    binary_result:
        if (!value)
            goto leave;
        sp[-2] = PyStackRef_FromPyObjectSteal(value);
        f->stackpointer = --sp;
        CLOSE(a);
        CLOSE(b);
        goto next;
    handle_BUILD_LIST:
        if (arg != 1)
            goto leave;
        value = PyList_New(1);
        if (!value)
            goto leave;
        PyList_SET_ITEM(value, 0, PyStackRef_AsPyObjectSteal(sp[-1]));
        sp[-1] = PyStackRef_FromPyObjectSteal(value);
        goto next;
    handle_STORE_SUBSCR:
        {
            a = sp[-1];
            b = sp[-2];
            if (!PyList_CheckExact(OBJ(b)) || !PyLong_CheckExact(OBJ(a)) ||
                !PyUnstable_Long_IsCompact((PyLongObject *)OBJ(a)))
                goto leave;
            Py_ssize_t i = PyUnstable_Long_CompactValue((PyLongObject *)OBJ(a));
            if (i < 0)
                i += PyList_GET_SIZE(OBJ(b));
            if (i < 0 || i >= PyList_GET_SIZE(OBJ(b)))
                goto leave;
            value = PyList_GET_ITEM(OBJ(b), i);
            PyList_SET_ITEM(OBJ(b), i, PyStackRef_AsPyObjectSteal(sp[-3]));
            sp -= 3;
            f->stackpointer = sp;
            Py_DECREF(value);
            CLOSE(a);
            CLOSE(b);
            goto next;
        }
    handle_GET_ITER:
        a = sp[-1];
        if (Py_TYPE(OBJ(a)) != &PyRange_Type)
            goto leave;
        value = PyObject_GetIter(OBJ(a));
        if (!value)
            goto leave;
        sp[-1] = PyStackRef_FromPyObjectSteal(value);
        *sp++ = PyStackRef_NULL;
        f->stackpointer = sp;
        CLOSE(a);
        goto next;
    handle_FOR_ITER:
        if (!PyStackRef_IsNull(sp[-1]) || Py_TYPE(OBJ(sp[-2])) != &PyRangeIter_Type)
            goto leave;
        value = PyIter_Next(OBJ(sp[-2]));
        if (!value) {
            if (PyErr_Occurred())
                goto leave;
            op = p->ops + op->target + 1; /* skip END_FOR, execute POP_ITER */
            continue;
        }
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        goto next;
    handle_POP_ITER:
        a = sp[-2];
        sp -= 2;
        f->stackpointer = sp;
        CLOSE(a);
        goto next;
    handle_POP_TOP:
        a = *--sp;
        f->stackpointer = sp;
        CLOSE(a);
        goto next;
    handle_NOP:
    handle_NOT_TAKEN:
        goto next;
    handle_RETURN_VALUE:
        *result = PyStackRef_AsPyObjectSteal(*--sp);
        status = 1;
        goto leave;
    handle_unimplemented:
        goto leave;
    next:
        op++;
    }
leave:
    f->stackpointer = sp;
    ts->current_frame = parent;
    f->previous = previous;
    ts->py_recursion_remaining++;
    _Py_LeaveRecursiveCallTstate(ts);
    if (!status && entry_method && !PyErr_Occurred())
        state->method_entries++;
    return PyErr_Occurred() ? -1 : status;
#undef OBJ
#undef OP_PUSH
#undef CLOSE
}
