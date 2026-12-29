/* The eval-frame ABI is deliberately pinned to the CPython 3.15 series. */
#define Py_BUILD_CORE_MODULE
#include <Python.h>
#include "internal/pycore_ceval.h"
#include "internal/pycore_object.h"
#include "internal/pycore_long.h"
#include "internal/pycore_interpframe.h"
#include "internal/pycore_interp_structs.h"
#define PSYCO_SCALAR_ENTRY 1
#include "native.h"
#include "function.h"
#include "fields.h"
#include "method-site.h"
#include "object-plan.h"
#include "internal/pycore_function.h"
#if PY_MAJOR_VERSION != 3 || PY_MINOR_VERSION != 15 || defined(Py_GIL_DISABLED)
#error "Psyco requires the standard GIL build of CPython 3.15"
#endif

typedef struct CodeState {
    int selected, attempted;
    unsigned calls;
    unsigned char misses, retry;
    unsigned char return_op, return_arg;
    Program *program;
    FieldPlan *fields;
    MethodSite *method;
    ObjectPlan *objects, *stream;
    /* Code extras own both ends. Unlink before either extra is freed. */
    struct CodeState *aliases, *next_alias;
    struct CodeState **alias_link;
} CodeState;
typedef struct {
    int active;
    unsigned long long attempts, compile_ns, initial_compiled, initial_entered;
    unsigned long long stream_rows, moved_fields;
    unsigned long long no_plan, backoff, numeric_misses, field_misses, exits[256], binary_exits[NB_OPARG_LAST + 1];
} Diagnostics;

typedef struct {
    Diagnostics diag;
    Py_ssize_t index;
    PyObject *compiler, *isinstance_builtin, *profile_globals;
    unsigned threshold, compiling;
    Py_ssize_t grouped_bytes;
    uint32_t last_numeric_version;
    CodeState *last_numeric;
    unsigned long long compiled, entered, deoptimized, method_entries, elided_tuples, inlined_arithmetic;
} State;
/* Each interpreter dictionary owns its module under the same immortal key. */
static PyObject state_key = _PyObject_HEAD_INIT(&PyBaseObject_Type);

/* Function objects may share their code across different globals dictionaries.
 * Apply the scope at entry, including calls through an already warmed plan. */
static inline int selected_for_call(State *s, CodeState *cs, PyObject *globals)
{
    if (cs && cs->selected)
        return cs->selected > 0;
    return s->threshold && (!s->profile_globals || s->profile_globals == globals);
}

static void unlink_alias(CodeState *code)
{
    if (!code->alias_link)
        return;
    *code->alias_link = code->next_alias;
    if (code->next_alias)
        code->next_alias->alias_link = code->alias_link;
    code->alias_link = NULL;
    code->next_alias = NULL;
}

static void link_alias(CodeState *source, CodeState *alias)
{
    alias->next_alias = source->aliases;
    alias->alias_link = &source->aliases;
    if (alias->next_alias)
        alias->next_alias->alias_link = &alias->next_alias;
    source->aliases = alias;
}

static void free_code(void *ptr)
{
    CodeState *cached = ptr;
    unlink_alias(cached);
    while (cached->aliases)
        unlink_alias(cached->aliases);
    free_program(cached->program);
    free_fields(cached->fields);
    PyMem_Free(cached->method);
    free_objects(cached->objects);
    free_objects(cached->stream);
    PyMem_Free(cached);
}

static CodeState *new_code(State *s, PyCodeObject *code)
{
    CodeState *cached = PyMem_Calloc(1, sizeof(*cached));
    if (!cached) {
        PyErr_NoMemory();
        return NULL;
    }
    if (PyUnstable_Code_SetExtra((PyObject *)code, s->index, cached) < 0) {
        PyMem_Free(cached);
        return NULL;
    }
    return cached;
}

static int monitored(PyThreadState *ts, PyCodeObject *code)
{
    static const _Py_GlobalMonitors empty = {0};
    return ts->c_tracefunc || ts->c_profilefunc ||
           memcmp(&ts->interp->monitors, &empty, sizeof(empty)) ||
           (code->_co_monitoring &&
            memcmp(&code->_co_monitoring->local_monitors, &empty, sizeof(empty)));
}

static int try_native(Program *p, PyThreadState *ts, _PyInterpreterFrame *frame, PyCodeObject *code,
                      PyObject **result)
{
    if (p->uses_marker && (!PyDict_CheckExact(frame->f_globals) || !PyDict_CheckExact(frame->f_builtins) ||
                           PyDict_GetItemString(frame->f_globals, "__in_psyco__") ||
                           PyDict_GetItemString(frame->f_builtins, "__in_psyco__") != Py_False))
        return 0;
    PollState poll = {&ts->eval_breaker, UINT32_MAX};
    if (p->batch) {
        PyObject *args[MAX_BYTE_ARGS];
        for (int i = 0; i < code->co_argcount + code->co_kwonlyargcount; i++) {
            if (PyStackRef_IsNullOrInt(frame->localsplus[i]))
                return 0;
            args[i] = PyStackRef_AsPyObjectBorrow(frame->localsplus[i]);
        }
        if (p->batch == GROUPED_ROWS)
            return group_rows(args[0], args[1], frame->f_globals, frame->f_builtins, &poll, result);
        if (p->batch == BYTE_LOOP)
            return run_byte_loop(p, args, &poll, result);
        if (p->batch == SCALED_TUPLE)
            return scaled_tuple(p, args, &poll, result);
        return filter_bytes(p, args[0], args[1], args[2], &poll, result);
    }
    if (p->reduction) {
        _PyStackRef ref = frame->localsplus[p->iterable];
        if (PyStackRef_IsNullOrInt(ref))
            return 0;
        return run_reduction(p, PyStackRef_AsPyObjectBorrow(ref), &poll, result);
    }
    /* The frontend caps the combined locals and operand stack. */
    int locals = code->co_nlocals, count = locals + code->co_stacksize + 1;
    Slot small[48], *slots = count <= 48 ? small : PyMem_Malloc(count * sizeof(Slot));
    if (!slots) {
        PyErr_NoMemory();
        return -1;
    }
    int status = 0;
    int nargs = code->co_argcount + code->co_kwonlyargcount;
    for (int i = 0; i < nargs; i++) {
        _PyStackRef ref = frame->localsplus[i];
        if (PyStackRef_IsNullOrInt(ref))
            goto done;
        PyObject *o = PyStackRef_AsPyObjectBorrow(ref);
        if (i == 0)
            p = variant_for(p, o);
        int ok = unbox(p, o, &slots[i]);
        if (ok != 1) {
            status = ok;
            goto done;
        }
    }
    for (int i = nargs; i < locals; i++)
        slots[i] = (Slot){0, UINTPTR_MAX};
    if (!run_program(p, slots, slots + locals, &poll))
        goto done;
    *result = box(p, slots[0]);
    status = *result ? 1 : -1;
done:
    if (slots != small)
        PyMem_Free(slots);
    return status;
}

/* RETURN_VALUE of one positional/keyword argument or a constant needs no
 * arithmetic plan. Keep the argument reference itself, including subclasses. */
static void detect_leaf_return(CodeState *cs, PyCodeObject *code)
{
    if (Py_SIZE(code) != 4 || code->co_nlocalsplus != code->co_nlocals)
        return;
    PyObject *bytes = PyCode_GetCode(code);
    if (!bytes)
        return;
    const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(bytes);
    if (b[0] == RESUME && !b[1] && b[6] == RETURN_VALUE) {
        int op = b[4], arg = b[5];
        if (((op == LOAD_FAST_BORROW || op == LOAD_FAST) &&
             arg < code->co_argcount + code->co_kwonlyargcount) ||
            (op == LOAD_CONST && arg < PyTuple_GET_SIZE(code->co_consts)) ||
            (op == LOAD_COMMON_CONSTANT && arg < NUM_COMMON_CONSTANTS) || op == LOAD_SMALL_INT) {
            cs->return_op = op;
            cs->return_arg = arg;
        }
    }
    Py_DECREF(bytes);
}

static inline PyObject *leaf_result(CodeState *cs, PyThreadState *ts, PyCodeObject *code,
                                    const _PyStackRef *locals)
{
    switch (cs->return_op) {
    case LOAD_SMALL_INT:
        return _PyLong_FromUnsignedChar(cs->return_arg);
    case LOAD_COMMON_CONSTANT:
        return ts->interp->common_consts[cs->return_arg];
    case LOAD_CONST:
        return PyTuple_GET_ITEM(code->co_consts, cs->return_arg);
    default: {
        _PyStackRef ref = locals[cs->return_arg];
        return PyStackRef_IsNullOrInt(ref) ? NULL : PyStackRef_AsPyObjectBorrow(ref);
    }
    }
}

static void retry_after_miss(CodeState *cs)
{
    /* Explicit binding remains eager. Reprobe occasionally so changing
     * receiver types or input distributions can recover automatically. */
    if (!cs->selected && (!cs->objects || !cs->objects->uses_marker)) {
        if (cs->misses < 7)
            cs->misses++;
        if (cs->misses >= 3)
            cs->retry = (1u << cs->misses) - 1;
    }
}

static PyObject *numeric_vectorcall(PyObject *, PyObject *const *, size_t, PyObject *);

#include "object-exec.h"

/* Admit a single large call before the normal call-count threshold. Only
 * inspect built-in storage; in particular never call user-defined __len__. */
static int large_batch_call(State *s, PyCodeObject *code, _PyInterpreterFrame *frame)
{
    int grouped = code->co_argcount == 2 && code->co_nlocals == 6 &&
                  Py_SIZE(code) * (Py_ssize_t)sizeof(_Py_CODEUNIT) == s->grouped_bytes;
    int nargs = code->co_argcount + code->co_kwonlyargcount;
    int filtered = nargs > 0 && nargs <= MAX_BYTE_ARGS && code->co_nlocals == nargs + 2 &&
                   !PyTuple_GET_SIZE(code->co_names) && Py_SIZE(code) <= 128;

    if ((!grouped && !filtered) || PyStackRef_IsNullOrInt(frame->localsplus[0]))
        return 0;
    PyObject *input = PyStackRef_AsPyObjectBorrow(frame->localsplus[0]);
    if (grouped)
        return PyIter_Check(input) || (plain_rows(input) && PySequence_Fast_GET_SIZE(input) >= 128);
    if (PyBytes_CheckExact(input))
        return PyBytes_GET_SIZE(input) >= 4096;
    if (PyMemoryView_Check(input))
        return PyMemoryView_GET_BUFFER(input)->len >= 4096;
    return 0;
}

static PyObject *evaluate_state(State *s, PyThreadState *ts, _PyInterpreterFrame *frame, int throwing)
{
    if (!s || frame->owner != FRAME_OWNED_BY_THREAD)
        goto fallback;
    PyCodeObject *code = _PyFrame_GetCode(frame);
    if (!(code->co_flags & CO_OPTIMIZED) ||
        code->co_flags & (CO_GENERATOR | CO_COROUTINE | CO_ASYNC_GENERATOR) ||
        PyBytes_GET_SIZE(code->co_exceptiontable) || code->co_ncellvars || code->co_nfreevars)
        goto fallback;
    CodeState *cached = NULL;
    if (PyUnstable_Code_GetExtra((PyObject *)code, s->index, (void **)&cached) < 0)
        goto error;
    if (!selected_for_call(s, cached, frame->f_globals))
        goto fallback;
    if (cached && cached->attempted && !cached->return_op && !cached->program &&
        !cached->fields && !cached->objects && !cached->method) {
        if (s->diag.active && !s->compiling)
            s->diag.no_plan++;
        goto fallback;
    }
    if (cached && !cached->selected && cached->retry) {
        if (s->diag.active && !s->compiling)
            s->diag.backoff++;
        cached->retry--;
        goto fallback;
    }
    if (!s->compiler || s->compiling || throwing ||
        frame->frame_obj || ts->py_recursion_remaining <= 1 ||
        (ts->eval_breaker & _PY_EVAL_EVENTS_MASK) ||
        frame->instr_ptr != _PyCode_CODE(code) || monitored(ts, code))
        goto fallback;
    if (!cached) {
        cached = new_code(s, code);
        if (!cached)
            goto error;
    }
    if (!cached->attempted) {
        if (!cached->selected && ++cached->calls < s->threshold && !large_batch_call(s, code, frame))
            goto fallback;
        cached->attempted = 1;
        s->compiling++;
        PyTime_t started = 0;
        if (s->diag.active) {
            s->diag.attempts++;
            PyTime_PerfCounterRaw(&started);
        }
        detect_leaf_return(cached, code);
        PyObject *plan = cached->return_op || PyErr_Occurred() ? NULL :
                         PyObject_CallOneArg(s->compiler, (PyObject *)code);
        if (plan && plan != Py_None) {
            if (code->co_argcount > 0 && PyTuple_CheckExact(plan) && PyTuple_GET_SIZE(plan) == 3)
                cached->fields = compile_fields(code, plan);
            else if (PyUnicode_CheckExact(plan) && PyUnicode_CompareWithASCIIString(plan, "method_prefix") == 0)
                cached->method = compile_method_site(code);
            else
                cached->program = assemble(code, plan);
        }
        if (!cached->return_op && !cached->program && !cached->fields && !PyErr_Occurred())
            cached->objects = compile_objects(code, 0);
        else if (cached->program && cached->program->batch == GROUPED_ROWS && !PyErr_Occurred())
            cached->stream = compile_objects(code, 1);
        Py_XDECREF(plan);
        s->compiling--;
        if (started && s->diag.active) {
            PyTime_t finished;
            if (!PyTime_PerfCounterRaw(&finished) && finished >= started)
                s->diag.compile_ns += finished - started;
        }
        if (PyErr_Occurred()) {
            if (!PyErr_ExceptionMatches(PyExc_Exception) ||
                PyErr_ExceptionMatches(PyExc_MemoryError))
                goto error;
            PyErr_Clear();
        }
        if (cached->return_op || cached->program || cached->fields || cached->objects)
            s->compiled++;
        if (((cached->program && !cached->program->batch && !cached->program->uses_marker) ||
             (cached->objects && (cached->objects->direct_return == DIRECT_FIELDS ||
                                  cached->objects->direct_return == DIRECT_TUPLE))) && code->co_argcount &&
            !(code->co_flags & (CO_VARARGS | CO_VARKEYWORDS)) && !code->co_kwonlyargcount &&
            code->co_nlocals + code->co_stacksize < 48) {
            PyFunctionObject *fn = _PyFrame_GetFunction(frame);
            if (fn->vectorcall == _PyFunction_Vectorcall)
                PyFunction_SetVectorcall(fn, numeric_vectorcall);
        }
        if (!selected_for_call(s, cached, frame->f_globals) ||
            monitored(ts, code) || (ts->eval_breaker & _PY_EVAL_EVENTS_MASK))
            goto fallback;
    }
    PyObject *result = NULL;
    if (cached->return_op) {
        result = Py_XNewRef(leaf_result(cached, ts, code, frame->localsplus));
    } else if (cached->stream && !PyStackRef_IsNullOrInt(frame->localsplus[0]) &&
               PyIter_Check(PyStackRef_AsPyObjectBorrow(frame->localsplus[0]))) {
        int status = run_objects(s, cached->stream, ts, frame, code, &result);
        if (status <= 0)
            return _PyEval_EvalFrameDefault(ts, frame, status < 0);
    } else if (cached->program) {
        if (try_native(cached->program, ts, frame, code, &result) < 0)
            goto error;
    } else if (cached->fields) {
        result = Py_XNewRef(run_fields(cached->fields, frame->f_globals, frame->localsplus));
        if (!result && PyErr_Occurred())
            goto error;
    } else if (cached->objects) {
        if (cached->objects->direct_return) {
            ObjectPlan *plan = cached->objects;
            _PyStackRef owner = frame->localsplus[plan->ops[1].arg];
            PyObject *rhs = plan->operand_constant;
            if (plan->operand_local) {
                _PyStackRef ref = frame->localsplus[plan->operand_local - 1];
                if (!PyStackRef_IsNullOrInt(ref))
                    rhs = PyStackRef_AsPyObjectBorrow(ref);
            }
            if (!PyStackRef_IsNullOrInt(owner))
                result = direct_object_return(s, ts, plan, PyStackRef_AsPyObjectBorrow(owner), rhs);
            if (result && (plan->direct_return == DIRECT_METHOD_ARITHMETIC || plan->direct_return == DIRECT_DOT)) {
                /* Promote after the receiver and operand guards have succeeded. */
                PyFunctionObject *fn = _PyFrame_GetFunction(frame);
                if (fn->vectorcall == _PyFunction_Vectorcall)
                    PyFunction_SetVectorcall(fn, numeric_vectorcall);
            }
            if (!result && PyErr_Occurred())
                goto error;
        }
        int status = result ? 1 : run_objects(s, cached->objects, ts, frame, code, &result);
        if (status <= 0) {
            if (!status)
                retry_after_miss(cached);
            return _PyEval_EvalFrameDefault(ts, frame, status < 0);
        }
    } else if (cached->method) {
        if (ts->eval_breaker == code->_co_instrumentation_version &&
            prepare_method_call(cached->method, code, frame))
            s->method_entries++;
        else if (PyErr_Occurred())
            goto error;
        goto fallback;
    }
    if (result) {
        cached->misses = 0;
        s->entered++;
        _PyEval_FrameClearAndPop(ts, frame);
        return result;
    }
    if (cached->fields || (cached->program && !cached->program->uses_marker && !cached->program->batch))
        retry_after_miss(cached);
    if (s->diag.active) {
        s->diag.numeric_misses += cached->program != NULL;
        s->diag.field_misses += cached->fields != NULL;
    }
    s->deoptimized++;
fallback:
    return _PyEval_EvalFrameDefault(ts, frame, throwing);
error:
    _PyEval_FrameClearAndPop(ts, frame);
    return NULL;
}

/* Only the main interpreter installs this entry point and can access its
 * borrowed state. Its interpreter dictionary owns the module until teardown. */
static State *main_state;

static PyObject *evaluate_main(PyThreadState *ts, _PyInterpreterFrame *frame, int throwing)
{
    return evaluate_state(main_state, ts, frame, throwing);
}

static State *interpreter_state(PyInterpreterState *interp)
{
    PyObject *module = interp->dict ? PyDict_GetItem(interp->dict, &state_key) : NULL;
    return module ? PyModule_GetState(module) : NULL;
}

static PyObject *evaluate(PyThreadState *ts, _PyInterpreterFrame *frame, int throwing)
{
    return evaluate_state(interpreter_state(ts->interp), ts, frame, throwing);
}

#if INLINE_NATIVE
/* The frame evaluator is pinned to CPython 3.15. Two base-2**PyLong_SHIFT
 * digits fit in a signed machine word for either supported digit size. */
static inline int word_argument(PyObject *arg, int64_t *out)
{
    if (!PyLong_CheckExact(arg))
        return 0;
    PyLongObject *n = (PyLongObject *)arg;
    if (PyUnstable_Long_IsCompact(n)) {
        *out = PyUnstable_Long_CompactValue(n);
        return 1;
    }
    if (_PyLong_DigitCount(n) == 2) {
        *out = two_digit_value(n);
        return 1;
    }
    int overflow;
    *out = PyLong_AsLongLongAndOverflow(arg, &overflow);
    return !overflow;
}
#endif

/* The first ordinary call compiles through PEP 523. Subsequent positional
 * calls can enter a pure numeric program without creating a Python frame. */
static PyObject *numeric_vectorcall(PyObject *callable, PyObject *const *args, size_t nargsf,
                                    PyObject *keywords)
{
    PyThreadState *ts = PyThreadState_Get();
    PyFunctionObject *fn = (PyFunctionObject *)callable;
    PyCodeObject *code = (PyCodeObject *)fn->func_code;
    Py_ssize_t nargs = PyVectorcall_NARGS(nargsf);
    if (keywords || nargs != code->co_argcount || ts->py_recursion_remaining <= 1 ||
        (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) & _PY_EVAL_EVENTS_MASK) || monitored(ts, code))
        goto fallback;
    State *s = ts->interp->eval_frame == evaluate_main ? main_state
               : ts->interp->eval_frame == evaluate    ? interpreter_state(ts->interp)
                                                       : NULL;
    if (!s || s->compiling)
        goto fallback;
    CodeState *cs = s->last_numeric;
    if (!code->co_version || s->last_numeric_version != code->co_version) {
        if (PyUnstable_Code_GetExtra((PyObject *)code, s->index, (void **)&cs) < 0)
            return NULL;
        if (!cs || !nargs ||
            (!(cs->objects && cs->objects->direct_return) &&
             (!cs->program || cs->program->batch || cs->program->uses_marker)) ||
            code->co_flags & (CO_VARARGS | CO_VARKEYWORDS) || code->co_kwonlyargcount ||
            code->co_nlocals + code->co_stacksize >= 48)
            goto fallback;
        s->last_numeric = cs;
        s->last_numeric_version = code->co_version;
    }
    if (!selected_for_call(s, cs, fn->func_globals) || (!cs->selected && cs->retry))
        goto fallback;
    if (cs->objects) {
        ObjectPlan *plan = cs->objects;
        PyObject *rhs = plan->operand_constant;
        if (plan->operand_local)
            rhs = args[plan->operand_local - 1];
        PyObject *value = direct_object_return(s, ts, plan, args[plan->ops[1].arg], rhs);
        if (!value)
            goto fallback;
        s->entered++;
        return value;
    }
    PollState poll = {&ts->eval_breaker, UINT32_MAX};
    Program *p = variant_for(cs->program, args[0]);
    PyObject *result = NULL;
#if INLINE_NATIVE
    if (nargs == 3 && p->add_scale) {
        /* Python adds the integers before converting the sum to double.
         * Leave rounding of wider sums to CPython. */
        int64_t a, b, sum;
        const int64_t limit = INT64_C(1) << 53;
        if (!word_argument(args[0], &a) || !word_argument(args[1], &b) ||
            __builtin_add_overflow(a, b, &sum))
            goto fallback;
        if (PyFloat_CheckExact(args[2])) {
            if (sum < -limit || sum > limit)
                goto fallback;
            result = PyFloat_FromDouble((double)sum * PyFloat_AS_DOUBLE(args[2]));
        } else {
            int64_t factor, product;
            if (!word_argument(args[2], &factor) ||
                __builtin_mul_overflow(sum, factor, &product))
                goto fallback;
            result = PyLong_FromLongLong(product);
        }
        if (result)
            s->entered++;
        return result;
    }
    if (p->scalar && nargs == 1) {
        int64_t bits, out;
        if (p->floating && PyFloat_CheckExact(args[0])) {
            double x = PyFloat_AS_DOUBLE(args[0]);
            memcpy(&bits, &x, sizeof(bits));
            p->scalar(bits, p->constants, &out);
            memcpy(&x, &out, sizeof(x));
            result = PyFloat_FromDouble(x);
        } else if (!p->floating && word_argument(args[0], &bits)) {
            if (!p->scalar(bits, p->constants, &out))
                goto fallback;
            result = PyLong_FromLongLong(out);
        } else
            goto fallback;
        if (result)
            s->entered++;
        return result;
    }
    if (p->binary_pair && nargs == 2) {
        int64_t left, right, out;
        if (!word_argument(args[0], &left) || !word_argument(args[1], &right) ||
            !p->binary_pair(left, right, &out))
            goto fallback;
        result = PyLong_FromLongLong(out);
        if (result)
            s->entered++;
        return result;
    }
#endif
    if (p->reduction) {
        int status = run_reduction(p, args[p->iterable], &poll, &result);
        if (status < 0)
            return NULL;
        if (!status)
            goto fallback;
    } else {
        Slot slots[48];
        for (int i = 0; i < nargs; i++) {
            int ok = unbox(p, args[i], &slots[i]);
            if (ok < 0)
                return NULL;
            if (!ok)
                goto fallback;
        }
        for (int i = (int)nargs; i < code->co_nlocals; i++)
            slots[i] = (Slot){0, UINTPTR_MAX};
        if (!run_program(p, slots, slots + code->co_nlocals, &poll))
            goto fallback;
        result = box(p, slots[0]);
    }
    if (result)
        s->entered++;
    return result;
fallback:
    if (PyErr_Occurred())
        return NULL;
    return _PyFunction_Vectorcall(callable, args, nargsf, keywords);
}

static int install_hook(void)
{
    PyInterpreterState *interp = PyInterpreterState_Get();
    int main = interp == PyInterpreterState_Main();
    _PyFrameEvalFunction hook = main ? evaluate_main : evaluate;
    _PyFrameEvalFunction previous = _PyInterpreterState_GetEvalFrameFunc(interp);
    if (previous == hook)
        return 0;
    if (previous != _PyEval_EvalFrameDefault) {
        PyErr_SetString(PyExc_RuntimeError, "another frame evaluator is already installed");
        return -1;
    }
    if (main)
        main_state = interpreter_state(interp);
    _PyInterpreterState_SetEvalFrameFunc(interp, hook);
    return 0;
}

static PyObject *set_compiler(PyObject *m, PyObject *args)
{
    State *s = PyModule_GetState(m);
    PyObject *fn;
    Py_ssize_t grouped_bytes = 0, filtered_bytes = 0;
    if (!PyArg_ParseTuple(args, "O|nn", &fn, &grouped_bytes, &filtered_bytes))
        return NULL;
    if (!PyCallable_Check(fn)) {
        PyErr_SetString(PyExc_TypeError, "expected compiler");
        return NULL;
    }
    s->grouped_bytes = grouped_bytes;
    /* Older frontends also supply the exact filtered-loop bytecode length. */
    Py_XSETREF(s->compiler, Py_NewRef(fn));
    Py_RETURN_NONE;
}

static PyObject *select_code(PyObject *m, PyObject *args)
{
    PyCodeObject *code, *source = NULL;
    int flag;
    if (!PyArg_ParseTuple(args, "O!i|O!", &PyCode_Type, &code, &flag, &PyCode_Type, &source))
        return NULL;
    if (flag < -1 || flag > 1) {
        PyErr_SetString(PyExc_ValueError, "invalid binding");
        return NULL;
    }
    State *s = PyModule_GetState(m);
    CodeState *c = NULL, *parent = NULL;
    if (source && source != code && flag == 1) {
        if (PyUnstable_Code_GetExtra((PyObject *)source, s->index, (void **)&parent) < 0)
            return NULL;
        if (!parent && !(parent = new_code(s, source)))
            return NULL;
        if (parent->selected < 0)
            flag = -1;
    }
    if (flag == 1 && install_hook() < 0)
        return NULL;
    if (PyUnstable_Code_GetExtra((PyObject *)code, s->index, (void **)&c) < 0)
        return NULL;
    if (!c && !(c = new_code(s, code)))
        return NULL;
    if (flag < 0) {
        c->selected = -1;
        unlink_alias(c);
        /* Disabling the original reaches live copies. Warm callers
         * continue to use their own selected flag. */
        while (c->aliases) {
            CodeState *alias = c->aliases;
            alias->selected = -1;
            unlink_alias(alias);
            /* Use the source's list as a worklist for nested copies.
             * No allocation or C recursion is needed on exclusion. */
            while (alias->aliases) {
                CodeState *child = alias->aliases;
                unlink_alias(child);
                link_alias(c, child);
            }
        }
    } else if (c->selected >= 0) {
        c->selected = flag;
        unlink_alias(c);
        if (flag == 1 && parent)
            link_alias(parent, c);
    }
    Py_RETURN_NONE;
}

static PyObject *set_mode(PyObject *m, PyObject *args)
{
    State *s = PyModule_GetState(m);
    PyObject *threshold, *scope = Py_None;
    if (!PyArg_ParseTuple(args, "O|O:_mode", &threshold, &scope))
        return NULL;
    if (scope != Py_None && !PyDict_Check(scope)) {
        PyErr_SetString(PyExc_TypeError, "expected a globals dictionary");
        return NULL;
    }
    unsigned long n = PyLong_AsUnsignedLong(threshold);
    if (PyErr_Occurred())
        return NULL;
    if (n > UINT_MAX) {
        PyErr_SetString(PyExc_ValueError, "threshold is too large");
        return NULL;
    }
    if (n && install_hook() < 0)
        return NULL;
    s->threshold = (unsigned)n;
    Py_XSETREF(s->profile_globals, n && scope != Py_None ? Py_NewRef(scope) : NULL);
    Py_RETURN_NONE;
}

static PyObject *stats(PyObject *m, PyObject *ignored)
{
    State *s = PyModule_GetState(m);
    return Py_BuildValue("(KK)", s->compiled, s->entered);
}
static PyObject *exit_counts(const unsigned long long *counters, unsigned count)
{
    PyObject *exits = PyDict_New();
    if (!exits)
        return NULL;
    for (unsigned i = 0; i < count; i++) {
        if (!counters[i])
            continue;
        PyObject *key = PyLong_FromUnsignedLong(i);
        PyObject *value = PyLong_FromUnsignedLongLong(counters[i]);
        int ok = key && value && PyDict_SetItem(exits, key, value) == 0;
        Py_XDECREF(key);
        Py_XDECREF(value);
        if (!ok) {
            Py_DECREF(exits);
            return NULL;
        }
    }
    return exits;
}

static PyObject *diagnostics(PyObject *m, PyObject *enable)
{
    State *s = PyModule_GetState(m);
    Diagnostics *d = &s->diag;
    if (enable == Py_True && !d->active) {
        *d = (Diagnostics){.active = 1, .initial_compiled = s->compiled, .initial_entered = s->entered};
        Py_RETURN_NONE;
    }
    if (enable != Py_False || !d->active) {
        PyErr_SetString(PyExc_ValueError, "start with True and finish with False");
        return NULL;
    }
    d->active = 0;
    PyObject *exits = exit_counts(d->exits, 256);
    if (!exits)
        return NULL;
    PyObject *binary = exit_counts(d->binary_exits, NB_OPARG_LAST + 1);
    if (!binary) {
        Py_DECREF(exits);
        return NULL;
    }
    return Py_BuildValue("{s:K,s:K,s:K,s:K,s:K,s:K,s:K,s:K,s:K,s:K,s:N,s:N}",
                         "attempts", d->attempts, "compile_ns", d->compile_ns,
                         "compiled", s->compiled - d->initial_compiled,
                         "completed", s->entered - d->initial_entered, "cached_no_plan", d->no_plan,
                         "backoff", d->backoff, "numeric_misses", d->numeric_misses,
                         "field_misses", d->field_misses, "stream_rows", d->stream_rows,
                         "moved_fields", d->moved_fields, "object_exits", exits, "binary_exits", binary);
}

static PyObject *method_entries(PyObject *m, PyObject *ignored)
{
    State *s = PyModule_GetState(m);
    return PyLong_FromUnsignedLongLong(s->method_entries);
}
static PyObject *elided_tuples(PyObject *m, PyObject *ignored)
{
    State *s = PyModule_GetState(m);
    return PyLong_FromUnsignedLongLong(s->elided_tuples);
}
static PyObject *inlined_arithmetic(PyObject *m, PyObject *ignored)
{
    State *s = PyModule_GetState(m);
    return PyLong_FromUnsignedLongLong(s->inlined_arithmetic);
}
static PyObject *code_backend(PyObject *m, PyObject *args)
{
    PyObject *code;
    int detail = 0;
    if (!PyArg_ParseTuple(args, "O!|p:_code_backend", &PyCode_Type, &code, &detail))
        return NULL;
    State *s = PyModule_GetState(m);
    CodeState *cs = NULL;
    if (PyUnstable_Code_GetExtra(code, s->index, (void **)&cs) < 0)
        return NULL;
    if (!cs || !cs->attempted)
        Py_RETURN_NONE;
#if INLINE_NATIVE
    if (detail && cs->program && cs->program->scalar)
        return PyUnicode_FromString("scalar");
#endif
    const char *backend = cs->return_op ? "return" : cs->program ? "numeric" : cs->fields ? "fields" :
                          cs->objects ? "object" : cs->method ? "method-prefix" : "python";
    return PyUnicode_FromString(backend);
}

static PyMethodDef methods[] = {{"_copy_function", copy_function, METH_VARARGS, NULL},
                                {"_set_compiler", set_compiler, METH_VARARGS, NULL},
                                {"_select", select_code, METH_VARARGS, NULL},
                                {"_mode", set_mode, METH_VARARGS, NULL},
                                {"native_stats", stats, METH_NOARGS, NULL},
                                {"cpu_features", simd_info, METH_VARARGS,
                                 "Return usable dispatch features and kernels for an input length."},
                                {"_diagnostics", diagnostics, METH_O, NULL},
                                {"_method_entries", method_entries, METH_NOARGS, NULL},
                                {"_elided_tuples", elided_tuples, METH_NOARGS, NULL},
                                {"_inlined_arithmetic", inlined_arithmetic, METH_NOARGS, NULL},
                                {"_code_backend", code_backend, METH_VARARGS, NULL},
                                {NULL}};
static int traverse(PyObject *m, visitproc visit, void *arg)
{
    State *s = PyModule_GetState(m);
    Py_VISIT(s->profile_globals);
    Py_VISIT(s->compiler);
    Py_VISIT(s->isinstance_builtin);
    return 0;
}
static int clear(PyObject *m)
{
    State *s = PyModule_GetState(m);
    if (!s)
        return 0;
    PyThreadState *ts = PyThreadState_GetUnchecked();
    if (ts) {
        _PyFrameEvalFunction hook = _PyInterpreterState_GetEvalFrameFunc(ts->interp);
        if (ts->interp == PyInterpreterState_Main()) {
            if (main_state == s) {
                if (hook == evaluate_main)
                    _PyInterpreterState_SetEvalFrameFunc(ts->interp, _PyEval_EvalFrameDefault);
                main_state = NULL;
            }
        } else if (hook == evaluate) {
            if (interpreter_state(ts->interp) == s)
                _PyInterpreterState_SetEvalFrameFunc(ts->interp, _PyEval_EvalFrameDefault);
        }
    }
    Py_CLEAR(s->profile_globals);
    Py_CLEAR(s->compiler);
    Py_CLEAR(s->isinstance_builtin);
    return 0;
}
static void free_module(void *m) { clear(m); }

static int exec_module(PyObject *m)
{
    pthread_once(&simd_once, init_simd);
    State *s = PyModule_GetState(m);
    s->index = PyUnstable_Eval_RequestCodeExtraIndex(free_code);
    if (s->index < 0) {
        PyErr_SetString(PyExc_RuntimeError, "no CPython code-extra slots available");
        return -1;
    }
    if (PyModule_AddStringConstant(m, "PROCESSOR", PSYCO_CPU) < 0)
        return -1;
    PyInterpreterState *interp = PyInterpreterState_Get();
    if (interp->builtins_copy) {
        PyObject *fn = PyDict_GetItemString(interp->builtins_copy, "isinstance");
        s->isinstance_builtin = Py_XNewRef(fn);
    }
    PyObject *dict = PyInterpreterState_GetDict(interp);
    if (!dict || PyDict_SetItem(dict, &state_key, m) < 0)
        return -1;
    if (interp == PyInterpreterState_Main() && _PyInterpreterState_GetEvalFrameFunc(interp) == evaluate_main)
        main_state = s;
    return 0;
}
static PyModuleDef_Slot slots[] = {
    {Py_mod_exec, exec_module},
    {Py_mod_multiple_interpreters, Py_MOD_PER_INTERPRETER_GIL_SUPPORTED},
    {0, NULL}};
static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_psyco", NULL, sizeof(State), methods, slots, traverse, clear, free_module};
PyMODINIT_FUNC PyInit__psyco(void) { return PyModuleDef_Init(&module); }
