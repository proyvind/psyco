#include "internal/pycore_long.h"
/* These operations use the interpreter's real locals and stack. On a guard
 * miss the default evaluator resumes at the current instruction, so writes
 * and calls from earlier blocks are never repeated. */

static PyObject *resolve_global(ObjectSite *site, _PyInterpreterFrame *f, PyObject *name)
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
        site->global.slot =
            site->global.index < 0 ? NULL : &DK_UNICODE_ENTRIES(d->ma_keys)[site->global.index].me_value;
    }
    if (site->global.index >= 0)
        return *site->global.slot;
    if (site->global.index != DKIX_EMPTY || !PyDict_CheckExact(f->f_builtins) ||
        !DK_IS_UNICODE(((PyDictObject *)f->f_builtins)->ma_keys))
        return NULL;
    PyDictObject *builtins = (PyDictObject *)f->f_builtins;
    PyObject *value;
    if (builtins->ma_values) {
        value = PyDict_GetItemWithError(f->f_builtins, name);
    } else {
        if (!site->global.builtin_version ||
            site->global.builtin_version != builtins->ma_keys->dk_version) {
            uint32_t version = 0;
            site->global.builtin_index =
                _PyDictKeys_StringLookupAndVersion(builtins->ma_keys, name, &version);
            site->global.builtin_version = version;
            site->global.builtin_slot =
                site->global.builtin_index < 0
                    ? NULL
                    : &DK_UNICODE_ENTRIES(builtins->ma_keys)[site->global.builtin_index].me_value;
        }
        value = site->global.builtin_slot ? *site->global.builtin_slot : NULL;
    }
    return site->global.marker && value == Py_False ? Py_True : value;
}

/* Version tags are unique for the lifetime of a cache entry. The common
 * global hit only needs the keys version and the current value. */
static inline __attribute__((always_inline)) PyObject *object_global(ObjectSite *site,
                                                                     _PyInterpreterFrame *f, PyObject *name)
{
    PyDictObject *d = (PyDictObject *)f->f_globals;
    if (PyDict_CheckExact(d) && !d->ma_values && site->global.version &&
        site->global.version == d->ma_keys->dk_version) {
        if (site->global.slot)
            return *site->global.slot;
        PyDictObject *builtins = (PyDictObject *)f->f_builtins;
        if (site->global.index == DKIX_EMPTY && PyDict_CheckExact(builtins) && !builtins->ma_values &&
            site->global.builtin_version && site->global.builtin_version == builtins->ma_keys->dk_version &&
            site->global.builtin_slot) {
            PyObject *value = *site->global.builtin_slot;
            return site->global.marker && value == Py_False ? Py_True : value;
        }
    }
    return resolve_global(site, f, name);
}

/* Check the monomorphic hit first. Keeping the tags together avoids
 * fetching four method payloads to resolve a polymorphic call. */
static inline ObjectLayout *cached_layout(ObjectSite *site, unsigned version)
{
    if (!version)
        return NULL;
    if (site->versions[0] == version)
        return site->layouts;
    for (int i = 1; i < 4; i++)
        if (site->versions[i] == version)
            return &site->layouts[i];
    return NULL;
}

static ObjectLayout *replace_layout(ObjectSite *site, unsigned version)
{
    unsigned i = site->next_layout++ % 4;
    site->versions[i] = version;
    site->layouts[i].way = i;
    return &site->layouts[i];
}

static ObjectLayout *resolve_field(ObjectOp *op, PyObject *obj, int write)
{
    PyTypeObject *type = Py_TYPE(obj);
    if ((size_t)type->tp_basicsize > UINT32_MAX || !PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) ||
        !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) ||
        (write ? type->tp_setattro != PyObject_GenericSetAttr
               : type->tp_getattro != PyObject_GenericGetAttr))
        return NULL;
    unsigned version = 0;
    PyObject *descr = _PyType_LookupRefAndVersion(type, op->name, &version);
    if (descr || !version) {
        Py_XDECREF(descr);
        return NULL;
    }
    Py_ssize_t index = _PyDictKeys_StringLookupSplit(((PyHeapTypeObject *)type)->ht_cached_keys, op->name);
    if (index < 0)
        return NULL;
    ObjectLayout *layout = replace_layout(op->cache, version);
    layout->version = version;
    layout->values_offset = (uint32_t)type->tp_basicsize;
    layout->index = index;
    op->primary = *layout;
    return layout;
}

static inline __attribute__((always_inline)) PyObject **object_field(ObjectOp *op, PyObject *obj, int write)
{
    unsigned version = Py_TYPE(obj)->tp_version_tag;
    ObjectLayout *layout = &op->primary;
    if (!version || version != layout->version) {
        layout = cached_layout(op->cache, version);
        if (!layout && !(layout = resolve_field(op, obj, write)))
            return NULL;
    }
    PyDictValues *v = (PyDictValues *)((char *)obj + layout->values_offset);
    if (v->valid && layout->index < v->capacity && !(write && _PyObject_GetManagedDict(obj)))
        return &v->values[layout->index];
    return NULL;
}

static ObjectLayout *resolve_method(ObjectOp *op, PyObject *obj)
{
    PyTypeObject *type = Py_TYPE(obj);
    if ((size_t)type->tp_basicsize > UINT32_MAX || !PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) ||
        type->tp_getattro != PyObject_GenericGetAttr)
        return NULL;
    PyObject *name = op->name;
    uint32_t kv = 0, tv = 0;
    if (type->tp_dictoffset || PyType_HasFeature(type, Py_TPFLAGS_MANAGED_DICT)) {
        if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES) || !_PyObject_InlineValues(obj)->valid)
            return NULL;
        PyDictKeysObject *keys = ((PyHeapTypeObject *)type)->ht_cached_keys;
        if (_PyDictKeys_StringLookupAndVersion(keys, name, &kv) != DKIX_EMPTY || !kv)
            return NULL;
    }
    PyObject *method = _PyType_LookupRefAndVersion(type, name, &tv);
    if (!method || !PyFunction_Check(method) || !tv) {
        Py_XDECREF(method);
        return NULL;
    }
    ObjectLayout *layout = replace_layout(op->cache, tv);
    layout->version = tv;
    layout->keys = kv;
    layout->values_offset = (uint32_t)type->tp_basicsize;
    layout->target = method;
    op->primary = *layout;
    Py_DECREF(method);
    return layout;
}

static inline __attribute__((always_inline)) ObjectLayout *object_method(ObjectOp *op, PyObject *obj)
{
    PyTypeObject *type = Py_TYPE(obj);
    unsigned version = type->tp_version_tag;
    ObjectLayout *layout = &op->primary;
    if (!version || version != layout->version)
        layout = cached_layout(op->cache, version);
    if (layout && (!layout->keys || (((PyHeapTypeObject *)type)->ht_cached_keys->dk_version == layout->keys &&
        ((PyDictValues *)((char *)obj + layout->values_offset))->valid)))
        return layout;
    return resolve_method(op, obj);
}

/* A tuple accessor may read slots, managed fields, or both. Properties,
 * custom attribute access and audited C members stay on CPython's path. */
static int resolve_projection(ObjectPlan *plan, PyObject *owner, unsigned count)
{
    PyTypeObject *type = Py_TYPE(owner);
    if (!PyType_HasFeature(type, Py_TPFLAGS_HEAPTYPE) || type->tp_getattro != PyObject_GenericGetAttr)
        return 0;
    ProjectionLayout layout = {0};
    for (unsigned i = 0; i < count; i++) {
        PyObject *name = plan->ops[2 + 2 * i].name;
        PyObject *descr = _PyType_LookupRefAndVersion(type, name, &layout.version);
        if (descr) {
            PyMemberDef *member = Py_IS_TYPE(descr, &PyMemberDescr_Type) ?
                                   ((PyMemberDescrObject *)descr)->d_member : NULL;
            int ok = member && PyObject_TypeCheck(owner, PyDescr_TYPE(descr)) &&
                     member->type == Py_T_OBJECT_EX && !member->flags &&
                     member->offset >= (Py_ssize_t)sizeof(PyObject) &&
                     member->offset <= type->tp_basicsize - (Py_ssize_t)sizeof(PyObject *) &&
                     member->offset % _Alignof(PyObject *) == 0;
            if (ok)
                layout.offsets[i] = member->offset;
            Py_DECREF(descr);
            if (!ok)
                return 0;
        } else {
            if (!PyType_HasFeature(type, Py_TPFLAGS_INLINE_VALUES))
                return 0;
            Py_ssize_t index = _PyDictKeys_StringLookupSplit(((PyHeapTypeObject *)type)->ht_cached_keys, name);
            if (index < 0)
                return 0;
            layout.offsets[i] = -1 - index;
        }
    }
    if (!layout.version)
        return 0;
    plan->projection = layout;
    return 1;
}

static int projection_items(ObjectPlan *plan, PyObject *owner, unsigned count, PyObject **items)
{
    if (!plan->projection.version || Py_TYPE(owner)->tp_version_tag != plan->projection.version) {
        if (!resolve_projection(plan, owner, count))
            return 0;
    }
    for (unsigned i = 0; i < count; i++) {
        Py_ssize_t offset = plan->projection.offsets[i];
        if (offset >= 0)
            items[i] = *(PyObject **)((char *)owner + offset);
        else {
            PyDictValues *v = _PyObject_InlineValues(owner);
            Py_ssize_t index = -1 - offset;
            if (!v->valid || index >= v->capacity)
                return 0;
            items[i] = v->values[index];
        }
        if (!items[i])
            return 0;
    }
    return 1;
}

static int unpack_projection(ObjectPlan *plan, PyObject *owner, _PyStackRef *dest)
{
    PyObject *items[MAX_PROJECTED_FIELDS];
    if (!projection_items(plan, owner, plan->projected, items))
        return 0;
    for (unsigned i = 0; i < plan->projected; i++)
        dest[plan->projected - 1 - i] = PyStackRef_FromPyObjectNew(items[i]);
    return 1;
}

static inline PyObject *compare_value(ObjectOp *op, unsigned kind, _PyInterpreterFrame *f,
                                      PyCodeObject *code)
{
    PyObject *value;
    switch (kind & 7) {
    case VALUE_LOCAL: {
        _PyStackRef ref = f->localsplus[op->arg];
        value = PyStackRef_IsNullOrInt(ref) ? NULL : PyStackRef_AsPyObjectBorrow(ref);
        break;
    }
    case VALUE_GLOBAL:
        value = object_global(op->cache, f, op->name);
        break;
    case VALUE_INT:
        value = _PyLong_FromUnsignedChar((unsigned char)op->arg);
        break;
    default:
        value = PyTuple_GET_ITEM(code->co_consts, op->arg);
        break;
    }
    if (value && (kind & VALUE_FIELD)) {
        op++;
        PyObject **slot = object_field(op, value, 0);
        return slot ? *slot : NULL;
    }
    return value;
}

static inline int compact_compare(int comparison, Py_ssize_t x, Py_ssize_t y)
{
    static const unsigned char masks[] = {2, 10, 8, 6, 4, 12};
    return !!(masks[comparison] & (x < y ? 2 : x > y ? 4 : 8));
}

/* Every compact Python integer converts to binary64 exactly. Wider integers
 * and user-defined operators must retain CPython's conversion semantics. */
static inline int exact_double(PyObject *value, double *out)
{
    if (PyFloat_CheckExact(value))
        *out = PyFloat_AS_DOUBLE(value);
    else if (PyLong_CheckExact(value) && PyUnstable_Long_IsCompact((PyLongObject *)value))
        *out = (double)PyUnstable_Long_CompactValue((PyLongObject *)value);
    else
        return 0;
    return 1;
}

/* A layout is usable only after every field has passed ordinary lookup.
 * The separate dot_index on each LOAD_ATTR survives independent branch entry. */
static int resolve_dot(ObjectOp *op, ObjectOp *end, PyObject *left, PyObject *right)
{
    op->dot.left_version = op->dot.right_version = 0;
    uint8_t lmax = 0, rmax = 0;
    for (ObjectOp *term = op; term < end; term += term == op ? 5 : 6) {
        PyObject **x = object_field(term + 1, left, 0);
        PyObject **y = object_field(term + 3, right, 0);
        if (!x || !y)
            return 0;
        uint8_t li = (uint8_t)(x - _PyObject_InlineValues(left)->values);
        uint8_t ri = (uint8_t)(y - _PyObject_InlineValues(right)->values);
        term[1].dot_index = li;
        term[3].dot_index = ri;
        if (li > lmax)
            lmax = li;
        if (ri > rmax)
            rmax = ri;
    }
    op->dot.left_max = lmax;
    op->dot.right_max = rmax;
    op->dot.left_version = Py_TYPE(left)->tp_version_tag;
    op->dot.right_version = Py_TYPE(right)->tp_version_tag;
    return op->dot.left_version && op->dot.right_version;
}

static PyObject *field_dot(ObjectOp *op, ObjectOp *end, PyObject *left, PyObject *right)
{
    if (!op->dot.left_version || !op->dot.right_version || op->dot.left_version != Py_TYPE(left)->tp_version_tag ||
        op->dot.right_version != Py_TYPE(right)->tp_version_tag) {
        if (!resolve_dot(op, end, left, right))
            return NULL;
    }
    PyDictValues *lv = _PyObject_InlineValues(left), *rv = _PyObject_InlineValues(right);
    if (!lv->valid || !rv->valid || op->dot.left_max >= lv->capacity || op->dot.right_max >= rv->capacity)
        return NULL;
    double total = 0.0;
    for (ObjectOp *term = op; term < end; term += term == op ? 5 : 6) {
        PyObject *x = lv->values[term[1].dot_index], *y = rv->values[term[3].dot_index];
        double l, r;
        if (!x || !y || !(PyFloat_CheckExact(x) || PyFloat_CheckExact(y)) ||
            !exact_double(x, &l) || !exact_double(y, &r))
            return NULL;
        /* The first product supplies the sign of zero. Every operation
         * rounds separately as in Python, also on FMA and x87 targets. */
        volatile double product = l * r;
        if (term == op)
            total = product;
        else {
            volatile double rounded = total + product;
            total = rounded;
        }
    }
    /* CPython's chosen NaN sign and payload can depend on operand order. */
    return Py_IS_NAN(total) ? NULL : PyFloat_FromDouble(total);
}

static inline int double_compare(int comparison, double x, double y)
{
    switch (comparison) {
    case Py_LT: return x < y;
    case Py_LE: return x <= y;
    case Py_EQ: return x == y;
    case Py_NE: return x != y;
    case Py_GT: return x > y;
    default: return x >= y;
    }
}

static inline int numeric_compare(int comparison, PyObject *a, PyObject *b)
{
    if (PyLong_CheckExact(a) && PyLong_CheckExact(b)) {
        if (!PyUnstable_Long_IsCompact((PyLongObject *)a) || !PyUnstable_Long_IsCompact((PyLongObject *)b))
            return -1;
        return compact_compare(comparison, PyUnstable_Long_CompactValue((PyLongObject *)a),
                                PyUnstable_Long_CompactValue((PyLongObject *)b));
    }
    double x, y;
    return exact_double(a, &x) && exact_double(b, &y) ? double_compare(comparison, x, y) : -1;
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
        if (PyFloat_CheckExact(a) || PyFloat_CheckExact(b)) {
            double x, y;
            if (!exact_double(a, &x) || !exact_double(b, &y) || (Py_IS_NAN(x) && Py_IS_NAN(y)))
                return NULL;
            switch (arg) {
            case NB_ADD:
            case NB_INPLACE_ADD: return PyFloat_FromDouble(x + y);
            case NB_SUBTRACT:
            case NB_INPLACE_SUBTRACT: return PyFloat_FromDouble(x - y);
            case NB_MULTIPLY:
            case NB_INPLACE_MULTIPLY: return PyFloat_FromDouble(x * y);
            case NB_TRUE_DIVIDE:
            case NB_INPLACE_TRUE_DIVIDE:
                return y == 0.0 ? NULL : PyFloat_FromDouble(x / y);
            }
        }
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

static inline __attribute__((always_inline)) CodeState *object_callee(State *state, PyThreadState *ts,
                                                                      ObjectCallTarget *target,
                                                                      PyFunctionObject *fn,
                                                                      PyCodeObject *child, int nargs,
                                                                      int allow_numeric)
{
    if ((fn->vectorcall != _PyFunction_Vectorcall && !(allow_numeric && fn->vectorcall == numeric_vectorcall)) ||
        (child->_co_monitoring && monitored(ts, child)))
        return NULL;
    CodeState *cs = NULL;
    if (target->version && target->version == child->co_version && target->nargs == nargs) {
        cs = target->state;
    } else {
        if (nargs != child->co_argcount || child->co_kwonlyargcount ||
            child->co_flags & (CO_VARARGS | CO_VARKEYWORDS))
            return NULL;
        if (PyUnstable_Code_GetExtra((PyObject *)child, state->index, (void **)&cs) < 0 || !cs)
            return NULL;
        target->version = child->co_version;
        target->state = cs;
        target->fields = NULL;
        target->nargs = nargs;
    }
    return selected_for_call(state, cs, fn->func_globals) ? cs : NULL;
}

/* The caller has checked that the opcode is +, - or *. Copy the values
 * out of their owners before allocating the result or reaching a callback. */
static PyObject *compact_arithmetic(int binary, PyObject *x, PyObject *y)
{
    if (PyLong_CheckExact(x) && PyLong_CheckExact(y) &&
        PyUnstable_Long_IsCompact((PyLongObject *)x) && PyUnstable_Long_IsCompact((PyLongObject *)y)) {
        int64_t l = PyUnstable_Long_CompactValue((PyLongObject *)x);
        int64_t r = PyUnstable_Long_CompactValue((PyLongObject *)y);
        return PyLong_FromLongLong(binary == NB_ADD ? l + r : binary == NB_SUBTRACT ? l - r : l * r);
    }
    if (PyFloat_CheckExact(x) && PyFloat_CheckExact(y)) {
        double l = PyFloat_AS_DOUBLE(x), r = PyFloat_AS_DOUBLE(y);
        return PyFloat_FromDouble(binary == NB_ADD ? l + r : binary == NB_SUBTRACT ? l - r : l * r);
    }
    return NULL;
}

static PyObject *field_arithmetic(ObjectOp *op, PyObject *owner)
{
    uint32_t version = Py_TYPE(owner)->tp_version_tag;
    ObjectLayout *left = &op[1].primary, *right = &op[3].primary;
    /* Ordinary lookup populates either cache on a miss. */
    if (!version || version != left->version || version != right->version)
        return NULL;
    PyDictValues *v = (PyDictValues *)((char *)owner + left->values_offset);
    if (!v->valid || left->index >= v->capacity || right->index >= v->capacity)
        return NULL;
    PyObject *x = v->values[left->index], *y = v->values[right->index];
    return x && y ? compact_arithmetic(op[4].arg, x, y) : NULL;
}

/* Each compact integer has at most PyLong_SHIFT magnitude bits. The first
 * result fits int64_t. Only the second multiplication can overflow. */
static PyObject *method_arithmetic(int inner, int outer, PyObject *x, PyObject *y, PyObject *rhs)
{
    if (PyLong_CheckExact(x) && PyLong_CheckExact(y) && PyLong_CheckExact(rhs) &&
        PyUnstable_Long_IsCompact((PyLongObject *)x) && PyUnstable_Long_IsCompact((PyLongObject *)y) &&
        PyUnstable_Long_IsCompact((PyLongObject *)rhs)) {
        int64_t a = PyUnstable_Long_CompactValue((PyLongObject *)x);
        int64_t b = PyUnstable_Long_CompactValue((PyLongObject *)y);
        int64_t c = PyUnstable_Long_CompactValue((PyLongObject *)rhs);
        int64_t v = inner == NB_ADD ? a + b : inner == NB_SUBTRACT ? a - b : a * b;
        if (outer == NB_MULTIPLY) {
            if (__builtin_mul_overflow(v, c, &v))
                return NULL;
        } else {
            v = outer == NB_ADD ? v + c : v - c;
        }
        return PyLong_FromLongLong(v);
    }
    if (PyFloat_CheckExact(x) && PyFloat_CheckExact(y)) {
        double a = PyFloat_AS_DOUBLE(x), b = PyFloat_AS_DOUBLE(y), c;
        if (PyFloat_CheckExact(rhs))
            c = PyFloat_AS_DOUBLE(rhs);
        else if (PyLong_CheckExact(rhs) && PyUnstable_Long_IsCompact((PyLongObject *)rhs))
            c = (double)PyUnstable_Long_CompactValue((PyLongObject *)rhs);
        else
            return NULL;
        /* Python rounds the method result to double before the caller uses it. */
        volatile double v = inner == NB_ADD ? a + b : inner == NB_SUBTRACT ? a - b : a * b;
        return PyFloat_FromDouble(outer == NB_ADD ? v + c : outer == NB_SUBTRACT ? v - c : v * c);
    }
    return NULL;
}

static PyObject *direct_object_return(State *s, PyThreadState *ts, ObjectPlan *caller, PyObject *owner,
                                      PyObject *rhs)
{
    if (ts->py_recursion_remaining <= 2)
        return NULL;
    ObjectOp *ops = caller->ops;
    if (caller->direct_return == DIRECT_DOT)
        return rhs ? field_dot(ops + 1, ops + ops[1].target, owner, rhs) : NULL;
    if (caller->direct_return == DIRECT_FIELDS)
        return field_arithmetic(ops + 1, owner);
    ObjectLayout *method = object_method(ops + 2, owner);
    if (!method)
        return NULL;
    PyFunctionObject *fn = (PyFunctionObject *)method->target;
    PyCodeObject *child = (PyCodeObject *)fn->func_code;
    int arithmetic = caller->direct_return == DIRECT_METHOD_ARITHMETIC;
    CodeState *cs = object_callee(s, ts, &ops[3].cache->calls[method->way], fn, child, 1, arithmetic);
    PyObject *items[2];
    if (!cs || !cs->objects)
        return NULL;
    PyObject *result;
    if (arithmetic) {
        if (!rhs || cs->objects->direct_return != DIRECT_FIELDS || !projection_items(cs->objects, owner, 2, items))
            return NULL;
        result = method_arithmetic(cs->objects->ops[5].arg, ops[5].arg, items[0], items[1], rhs);
    } else {
        if (cs->objects->projected != 2 || !projection_items(cs->objects, owner, 2, items))
            return NULL;
        result = compact_arithmetic(ops[7].arg, items[0], items[1]);
    }
    if (result) {
        if (arithmetic)
            s->inlined_arithmetic++;
        else
            s->elided_tuples++;
        s->entered++;
    }
    return result;
}

static int run_objects(State *, ObjectPlan *, PyThreadState *, _PyInterpreterFrame *, PyCodeObject *,
                       PyObject **);

/* The usual child was pushed in the caller's existing stack chunk and
 * returned before anyone requested its frame object or locals mapping. */
static inline void pop_object_frame(PyThreadState *ts, _PyInterpreterFrame *f)
{
    if (f->frame_obj || f->f_locals || (PyObject **)f == ts->datastack_chunk->data) {
        _PyEval_FrameClearAndPop(ts, f);
        return;
    }
    _PyThreadState_UpdateLastProfiledFrame(ts, f, ts->current_frame);
    _PyStackRef *top = f->stackpointer;
    f->stackpointer = f->localsplus;
    while (top > f->localsplus) {
        top--;
        PyStackRef_XCLOSE(*top);
    }
    PyStackRef_CLEAR(f->f_funcobj);
    PyStackRef_CLEAR(f->f_executable);
    ts->datastack_top = (PyObject **)f;
}

static PyObject *enter_object(State *state, PyThreadState *ts, _PyInterpreterFrame *caller,
                              _PyStackRef callable, const _PyStackRef *args, int n, PyCodeObject *code,
                              CodeState *cs)
{
    _PyInterpreterFrame *frame = _PyFrame_PushUnchecked(ts, callable, code->co_nlocalsplus, caller);
    _PyStackRef *locals = frame->localsplus + n;
    switch (code->co_nlocalsplus - n) {
    default:
        for (int i = n + 3; i < code->co_nlocalsplus; i++)
            frame->localsplus[i] = PyStackRef_NULL;
        /* fall through */
    case 3:
        locals[2] = PyStackRef_NULL; /* fall through */
    case 2:
        locals[1] = PyStackRef_NULL; /* fall through */
    case 1:
        locals[0] = PyStackRef_NULL; /* fall through */
    case 0:
        break;
    }
    /* Match CALL_PY_EXACT_ARGS: ownership of the stack references
     * moves to the new frame, including borrowed arguments. */
    switch (n) {
    default:
        memcpy(frame->localsplus, args, n * sizeof(*args));
        break;
    case 3:
        frame->localsplus[2] = args[2]; /* fall through */
    case 2:
        frame->localsplus[1] = args[1]; /* fall through */
    case 1:
        frame->localsplus[0] = args[0]; /* fall through */
    case 0:
        break;
    }
    PyObject *result = NULL;
    /* Direct calls share the retry budget with normal frame entry. */
    if (!cs->selected && cs->retry) {
        cs->retry--;
        if (state->diag.active)
            state->diag.backoff++;
        return _PyEval_EvalFrameDefault(ts, frame, 0);
    }
    int done = run_objects(state, cs->objects, ts, frame, code, &result);
    if (done <= 0) {
        if (!done)
            retry_after_miss(cs);
        return _PyEval_EvalFrameDefault(ts, frame, done < 0);
    }
    cs->misses = 0;
    state->entered++;
    pop_object_frame(ts, frame);
    return result;
}

static PyObject *object_call(State *state, PyThreadState *ts, _PyInterpreterFrame *caller, ObjectSite *site,
                             _PyStackRef *start, int argc, int *transferred)
{
    int skip = PyStackRef_IsNull(start[1]);
    int n = argc + 1 - skip;
    _PyStackRef *args = start + 1 + skip;
    PyObject *callable = PyStackRef_AsPyObjectBorrow(start[0]);
    if (PyFunction_Check(callable) && ts->py_recursion_remaining > 1) {
        PyFunctionObject *fn = (PyFunctionObject *)callable;
        PyCodeObject *code = (PyCodeObject *)fn->func_code;
        ObjectCallTarget *target = &site->calls[code->co_version % 4];
        CodeState *cs = object_callee(state, ts, target, fn, code, n, 0);
        PyObject *result = NULL;
        if (cs && cs->return_op) {
            result = leaf_result(cs, ts, code, args);
            if (result) {
                state->entered++;
                return Py_NewRef(result);
            }
        } else if (cs && cs->fields) {
            result = Py_XNewRef(run_fields(cs->fields, fn->func_globals, args));
            if (result) {
                state->entered++;
                return result;
            }
            if (PyErr_Occurred())
                return NULL;
        } else if (cs && cs->objects && _PyThreadState_HasStackSpace(ts, code->co_framesize)) {
            caller->stackpointer = start;
            *transferred = 1;
            return enter_object(state, ts, caller, start[0], args, n, code, cs);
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
/* Keep a distinct indirect branch at each threaded dispatch site. */
#if defined(__GNUC__) && !defined(__clang__) && defined(__x86_64__)
__attribute__((optimize("no-crossjumping", "no-gcse")))
#endif
static int run_objects(State *state, ObjectPlan *p, PyThreadState *ts, _PyInterpreterFrame *f,
                       PyCodeObject *code, PyObject **result)
{
#define OBJECT_TARGET(name) [name] = &&handle_##name
    static const void *const handlers[] = {
        OBJECT_TARGET(LOAD_FAST_BORROW_LOAD_FAST_BORROW),
        OBJECT_TARGET(STREAM_ROW),
        OBJECT_TARGET(BUILD_MAP),
        OBJECT_TARGET(FIELD_ARITHMETIC),
        OBJECT_TARGET(FIELD_DOT),
        OBJECT_TARGET(WALK_FIELD),
        OBJECT_TARGET(VALUE_COMPARE_BRANCH),
        OBJECT_TARGET(UPDATE_LOCAL_FIELD),
        OBJECT_TARGET(UPDATE_GLOBAL_FIELD),
        OBJECT_TARGET(LOCAL_FIELD_ARG_METHOD),
        OBJECT_TARGET(GLOBAL_ARG_METHOD),
        OBJECT_TARGET(STACK_TO_LOCAL_FIELD),
        OBJECT_TARGET(FIELD_TO_FIELD),
        OBJECT_TARGET(LOCAL_ARG_METHOD),
        OBJECT_TARGET(LOCAL_PAIR_METHOD),
        OBJECT_TARGET(LOCAL_PAIR_FIELD_METHOD),
        OBJECT_TARGET(SET_LOCAL_FIELD),
        OBJECT_TARGET(SET_CONSTANT_FIELD),
        OBJECT_TARGET(CHECK_INSTANCE),
        OBJECT_TARGET(LOCAL_COPY),
        OBJECT_TARGET(LOCAL_NONE_BRANCH),
        OBJECT_TARGET(GLOBAL_BOOL_BRANCH),
        OBJECT_TARGET(LOCAL_FIELD),
        OBJECT_TARGET(LOCAL_FIELD_STORE),
        OBJECT_TARGET(LOCAL_FIELD_STORE_TEST),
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
        OBJECT_TARGET(ACCUMULATE_PAIR),
        OBJECT_TARGET(BUILD_TUPLE),
        OBJECT_TARGET(UNPACK_SEQUENCE),
        OBJECT_TARGET(STORE_FAST_STORE_FAST),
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
            if (opcode == LOCAL_CALL0 && i + 4 < p->count && p->ops[i + 3].op == TO_BOOL &&
                (p->ops[i + 4].op == POP_JUMP_IF_TRUE || p->ops[i + 4].op == POP_JUMP_IF_FALSE))
                p->ops[i].handler = &&handle_field_predicate;
        }
    }
    _PyInterpreterFrame *parent = ts->current_frame, *previous = f->previous;
    _PyStackRef *base = _PyFrame_Stackbase(f), *sp = f->stackpointer;
    if (sp != base)
        return 0;
    uintptr_t breaker = _Py_atomic_load_uintptr_relaxed(&ts->eval_breaker);
    if (breaker != code->_co_instrumentation_version) {
        /* A previous monitoring session can leave a fresh code object one
         * version behind. Synchronize as RESUME would before consuming input. */
        if ((breaker & _PY_EVAL_EVENTS_MASK) || monitored(ts, code))
            return 0;
        if (_Py_Instrument(code, ts->interp) < 0)
            return -1;
        if (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != code->_co_instrumentation_version ||
            monitored(ts, code))
            return 0;
    }
    if (_Py_EnterRecursiveCallTstate(ts, " while calling a Python object"))
        return -1;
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
    int arg;
    PyObject *value;
    _PyStackRef a, b;
    /* Publish the frame before an instruction can call arbitrary Python.
     * Guard misses also publish the exact bytecode offset at leave. */
#define PUBLISH()                                                                                          \
    do {                                                                                                   \
        f->instr_ptr = bytecode + op->offset;                                                              \
        f->stackpointer = sp;                                                                              \
    } while (0)
#define PURE_DISPATCH()                                                                                    \
    do {                                                                                                   \
        arg = op->arg;                                                                                     \
        goto * op->handler;                                                                                \
    } while (0)
#define DISPATCH()                                                                                         \
    do {                                                                                                   \
        if (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != entry_version || f->frame_obj)           \
            goto leave;                                                                                    \
        PURE_DISPATCH();                                                                                   \
    } while (0)
#define NEXT()                                                                                             \
    do {                                                                                                   \
        op = op->fallthrough;                                                                              \
        DISPATCH();                                                                                        \
    } while (0)
#define PURE_NEXT()                                                                                        \
    do {                                                                                                   \
        op = op->fallthrough;                                                                              \
        PURE_DISPATCH();                                                                                   \
    } while (0)
    DISPATCH();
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
            op = op[1].taken;
            DISPATCH();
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
        PyObject **slot = object_field(load, cursor, 0);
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
            op = op[1].taken;
        DISPATCH(); /* Poll and revalidate on a long or heterogeneous chain. */
    }
handle_UPDATE_LOCAL_FIELD:
handle_UPDATE_GLOBAL_FIELD:
    {
        PyObject *owner;
        if (op->op == UPDATE_LOCAL_FIELD) {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            owner = OBJ(a);
        } else {
            owner = object_global(op->cache, f, op->name);
            if (!owner)
                goto leave;
        }
        /* Reading and writing must both obey generic attribute access.
         * The write cache checks for a descriptor and a materialized dict. */
        if (Py_TYPE(owner)->tp_getattro != PyObject_GenericGetAttr)
            goto leave;
        PyObject **slot = object_field(op + 6, owner, 1);
        if (!slot || !*slot || !PyLong_CheckExact(*slot) ||
            !PyUnstable_Long_IsCompact((PyLongObject *)*slot))
            goto leave;
        Py_ssize_t x = PyUnstable_Long_CompactValue((PyLongObject *)*slot);
        int k = op[3].arg;
        switch (op[4].arg) {
        case NB_INPLACE_ADD:
            x += k;
            break;
        case NB_INPLACE_SUBTRACT:
            x -= k;
            break;
        default:
            if (x < 0)
                goto leave;
            x >>= 1;
        }
        value = PyLong_FromSsize_t(x);
        if (!value) {
            /* The object and its old value still belong to the caller. */
            op += 4;
            goto leave;
        }
        Py_SETREF(*slot, value);
        op += 6;
        PURE_NEXT();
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
            PyObject **slot = object_field(store, OBJ(a), 1);
            if (!slot)
                goto leave;
            PyObject *old = *slot;
            if (!old) {
                PyDictValues *v = _PyObject_InlineValues(OBJ(a));
                _PyDictValues_AddToInsertionOrder(v, slot - v->values);
            }
            *slot = Py_NewRef(value);
            op = store;
            PUBLISH();
            Py_XDECREF(old);
            NEXT();
        }
    handle_CHECK_INSTANCE:
        {
            PyObject *fn = object_global(op->cache, f, op->name);
            if (!fn || fn != state->isinstance_builtin)
                goto leave;
            a = f->localsplus[op[1].arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            PyObject *type = object_global(op[2].cache, f, op[2].name);
            if (type != (PyObject *)Py_TYPE(OBJ(a)))
                goto leave;
            op = op[5].taken;
            PURE_DISPATCH();
        }
    handle_LOCAL_COPY:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        b = PyStackRef_DUP(a);
        op++;
        a = f->localsplus[op->arg];
        f->localsplus[op->arg] = b;
        PUBLISH();
        PyStackRef_XCLOSE(a);
        NEXT();
    handle_LOCAL_NONE_BRANCH:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        op++;
        op = (OBJ(a) == Py_None) == (op->op == POP_JUMP_IF_NONE) ? op->taken : op->fallthrough;
        PURE_DISPATCH();
    handle_GLOBAL_BOOL_BRANCH:
        value = object_global(op->cache, f, op->name);
        if (value != Py_True && value != Py_False)
            goto leave;
        op += 2;
        op = (value == Py_True) == (op->op == POP_JUMP_IF_TRUE) ? op->taken : op->fallthrough;
        PURE_DISPATCH();
    handle_FIELD_TO_FIELD:
    handle_STACK_TO_LOCAL_FIELD:
        {
            ObjectOp *owner = op;
            if (op->op == FIELD_TO_FIELD) {
                a = f->localsplus[arg];
                if (PyStackRef_IsNullOrInt(a))
                    goto leave;
                ObjectOp *load = op + 1;
                PyObject **src = object_field(load, OBJ(a), 0);
                if (!src || !*src)
                    goto leave;
                OP_PUSH(*src);
                owner += 2;
                op = owner;
            }
            a = f->localsplus[owner->arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            ObjectOp *store = owner + 1;
            PyObject **dst = object_field(store, OBJ(a), 1);
            if (!dst)
                goto leave;
            PyObject *old = *dst;
            if (!old) {
                PyDictValues *v = _PyObject_InlineValues(OBJ(a));
                _PyDictValues_AddToInsertionOrder(v, dst - v->values);
            }
            *dst = PyStackRef_AsPyObjectSteal(*--sp);
            op = store;
            PUBLISH();
            Py_XDECREF(old);
            NEXT();
        }
    handle_FIELD_DOT: {
        a = f->localsplus[arg];
        b = f->localsplus[op[2].arg];
        if (PyStackRef_IsNullOrInt(a) || PyStackRef_IsNullOrInt(b))
            goto leave;
        ObjectOp *end = p->ops + op->target;
        value = field_dot(op, end, OBJ(a), OBJ(b));
        if (!value)
            goto leave;
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        op = end;
        DISPATCH();
    }
    handle_FIELD_ARITHMETIC:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        value = field_arithmetic(op, OBJ(a));
        if (!value && !PyErr_Occurred())
            goto handle_LOCAL_FIELD;
        op += 4;
        if (!value)
            goto leave;
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        NEXT();
    handle_LOCAL_FIELD_STORE_TEST:
    handle_LOCAL_FIELD:
    handle_LOCAL_FIELD_STORE:
    handle_LOCAL_FIELD_NONE_BRANCH:
        {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            ObjectOp *load = op + 1;
            PyObject **slot = object_field(load, OBJ(a), 0);
            if (!slot || !*slot)
                goto leave;
            value = *slot;
            if (op->op == LOCAL_FIELD_NONE_BRANCH) {
                op += 2;
                op = (value == Py_None) == (op->op == POP_JUMP_IF_NONE) ? op->taken : op->fallthrough;
                DISPATCH();
            }
            if (op->op == LOCAL_FIELD_STORE || op->op == LOCAL_FIELD_STORE_TEST) {
                int test = op->op == LOCAL_FIELD_STORE_TEST;
                op += 2;
                b = f->localsplus[op->arg];
                f->localsplus[op->arg] = PyStackRef_FromPyObjectNew(value);
                PUBLISH();
                PyStackRef_XCLOSE(b);
                if (test) {
                    op++;
                    if (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != entry_version || f->frame_obj)
                        goto leave;
                    op++;
                    op = (value == Py_None) == (op->op == POP_JUMP_IF_NONE) ? op->taken : op->fallthrough;
                    PURE_DISPATCH();
                }
            } else {
                OP_PUSH(value);
                op++;
            }
            NEXT();
        }
    handle_field_predicate:
#if INLINE_NATIVE
        {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a) || ts->py_recursion_remaining <= 1)
                goto handle_LOCAL_CALL0;
            PyObject *owner = OBJ(a);
            ObjectLayout *method = object_method(op + 1, owner);
            if (!method)
                goto handle_LOCAL_CALL0;
            ObjectCallTarget *binding = &op[2].cache->calls[method->way];
            PyFunctionObject *fn = (PyFunctionObject *)method->target;
            FieldLayout *layout = binding->fields;
            if (!layout || !binding->version || binding->version != fn->func_version ||
                binding->nargs != 1 || layout->version != method->version || !layout->reader ||
                ((PyCodeObject *)fn->func_code)->_co_monitoring ||
                !selected_for_call(state, binding->state, fn->func_globals))
                goto handle_LOCAL_CALL0;
            PyDictValues *values = (PyDictValues *)((char *)owner + method->values_offset);
            if (values->capacity < layout->required)
                goto handle_LOCAL_CALL0;
            value = layout->reader(values->values, layout->indices, Py_True, Py_False);
            if (value != Py_True && value != Py_False)
                goto handle_LOCAL_CALL0;
            state->entered++;
            if (op == p->ops + 1)
                entry_method = 1;
            ObjectOp *branch = op + 4;
            op = (value == Py_True) == (branch->op == POP_JUMP_IF_TRUE) ? branch->taken
                                                                        : branch->fallthrough;
            PURE_DISPATCH();
        }
#endif
    handle_LOCAL_FIELD_ARG_METHOD:
    handle_GLOBAL_ARG_METHOD:
    handle_LOCAL_ARG_METHOD:
    handle_LOCAL_PAIR_METHOD:
    handle_LOCAL_PAIR_FIELD_METHOD:
    handle_LOCAL_CALL0:
    handle_LOCAL_METHOD:
        {
            a = f->localsplus[arg];
            if (PyStackRef_IsNullOrInt(a))
                goto leave;
            ObjectOp *load = op + 1;
            PyObject *owner = OBJ(a);
            ObjectLayout *target = object_method(load, owner);
            if (!target) {
                *sp++ = PyStackRef_Borrow(a);
                NEXT(); /* resume with ordinary LOAD_ATTR */
            }
            PyObject *method = target->target;
            if (op == p->ops + 1)
                entry_method = 1;
            unsigned form = op->op;
            if (form != LOCAL_METHOD && ts->py_recursion_remaining > 1) {
                ObjectOp *call = op->taken;
                int nargs = call->arg + 1;
                ObjectCallTarget *binding = &call->cache->calls[target->way];
                PyFunctionObject *fn = (PyFunctionObject *)method;
                PyCodeObject *child = (PyCodeObject *)fn->func_code;
                CodeState *cs;
                if (binding->version && binding->version == fn->func_version && binding->nargs == nargs &&
                    !child->_co_monitoring) {
                    cs = binding->state;
                    if (!selected_for_call(state, cs, fn->func_globals))
                        cs = NULL;
                } else {
                    cs = object_callee(state, ts, binding, fn, child, nargs, 0);
                }
                if (form == LOCAL_CALL0 && cs && cs->objects && cs->objects->projected &&
                    call[1].op == UNPACK_SEQUENCE && cs->objects->projected == call[1].arg &&
                    unpack_projection(cs->objects, owner, sp)) {
                    sp += call[1].arg;
                    state->entered++;
                    state->elided_tuples++;
                    op = call + 2;
                    DISPATCH();
                }
                if (cs && (cs->return_op || cs->fields ||
                           (cs->objects && _PyThreadState_HasStackSpace(ts, child->co_framesize)))) {
                    _PyStackRef args[3];
                    PyObject *from_attribute = NULL;
                    args[0] = PyStackRef_Borrow(a);
                    if (form == GLOBAL_ARG_METHOD) {
                        from_attribute = object_global(op[2].cache, f, op[2].name);
                        if (!from_attribute)
                            goto leave;
                    } else if (nargs > 1) {
                        unsigned pair = op[2].arg;
                        b = f->localsplus[nargs == 3 ? pair >> 4 : pair];
                        if (PyStackRef_IsNullOrInt(b))
                            goto leave;
                        args[1] = PyStackRef_Borrow(b);
                        if (nargs == 3) {
                            b = f->localsplus[pair & 15];
                            if (PyStackRef_IsNullOrInt(b))
                                goto leave;
                            args[2] = PyStackRef_Borrow(b);
                        }
                        if (form == LOCAL_PAIR_FIELD_METHOD || form == LOCAL_FIELD_ARG_METHOD) {
                            PyObject **slot = object_field(op + 3, OBJ(b), 0);
                            if (!slot || !*slot)
                                goto leave;
                            from_attribute = *slot;
                        }
                    }
                    if (cs->objects) {
                        if (from_attribute)
                            args[nargs - 1] = PyStackRef_FromPyObjectNew(from_attribute);
                        op = call;
                        PUBLISH();
                        value = enter_object(state, ts, f, PyStackRef_FromPyObjectNew(method), args, nargs,
                                             child, cs);
                        goto finish_call;
                    }
                    if (from_attribute)
                        args[nargs - 1] = PyStackRef_FromPyObjectBorrow(from_attribute);
                    if (cs->return_op) {
                        value = leaf_result(cs, ts, child, args);
                    } else if (binding->fields && binding->fields->version == target->version) {
                        PyDictValues *values = (PyDictValues *)((char *)owner + target->values_offset);
                        value = binding->fields->required <= values->capacity
                                    ? run_resolved_fields(cs->fields, owner, values, binding->fields, args)
                                    : NULL;
                    } else {
                        value = run_fields(cs->fields, fn->func_globals, args);
                        if (value && !cs->fields->global) {
                            for (unsigned i = 0; i < FIELD_CACHE_SIZE; i++) {
                                FieldLayout *layout = &cs->fields->layouts[i];
                                if (layout->version == target->version) {
                                    binding->fields = layout;
                                    break;
                                }
                            }
                        }
                    }
                    if (!value)
                        goto leave;
                    state->entered++;
                    op = call + 1;
                    if (op->op == TO_BOOL && (value == Py_True || value == Py_False) &&
                        (op[1].op == POP_JUMP_IF_TRUE || op[1].op == POP_JUMP_IF_FALSE)) {
                        op++;
                        op = (value == Py_True) == (op->op == POP_JUMP_IF_TRUE) ? op->taken
                                                                                : op->fallthrough;
                    } else if (op->op == POP_TOP) {
                        PURE_NEXT();
                    } else if (op->op == RETURN_VALUE) {
                        *result = Py_NewRef(value);
                        status = 1;
                        goto leave;
                    } else {
                        OP_PUSH(value);
                    }
                    PURE_DISPATCH();
                }
            }
            OP_PUSH(method);
            *sp++ = PyStackRef_Borrow(a);
            op += 2;
            DISPATCH();
        }
    handle_LOAD_FAST_BORROW:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        *sp++ = PyStackRef_Borrow(a);
        PURE_NEXT();
    handle_LOAD_FAST:
        a = f->localsplus[arg];
        if (PyStackRef_IsNullOrInt(a))
            goto leave;
        *sp++ = PyStackRef_DUP(a);
        PURE_NEXT();
    handle_LOAD_FAST_BORROW_LOAD_FAST_BORROW:
        a = f->localsplus[arg >> 4];
        b = f->localsplus[arg & 15];
        if (PyStackRef_IsNullOrInt(a) || PyStackRef_IsNullOrInt(b))
            goto leave;
        *sp++ = PyStackRef_Borrow(a);
        *sp++ = PyStackRef_Borrow(b);
        PURE_NEXT();
    handle_STORE_FAST:
        a = f->localsplus[arg];
        f->localsplus[arg] = *--sp;
        PUBLISH();
        PyStackRef_XCLOSE(a);
        NEXT();
    handle_LOAD_CONST:
        OP_PUSH(PyTuple_GET_ITEM(code->co_consts, arg));
        PURE_NEXT();
    handle_LOAD_COMMON_CONSTANT:
        OP_PUSH(ts->interp->common_consts[arg]);
        PURE_NEXT();
    handle_LOAD_SMALL_INT:
        OP_PUSH(_PyLong_FromUnsignedChar((unsigned char)arg));
        PURE_NEXT();
    handle_LOAD_GLOBAL:
        value = object_global(op->cache, f, op->name);
        if (!value)
            goto leave;
        OP_PUSH(value);
        if (arg & 1)
            *sp++ = PyStackRef_NULL;
        PURE_NEXT();
    handle_LOAD_ATTR:
        PUBLISH();
        {
            a = sp[-1];
            PyObject *name = op->name;
            if (arg & 1) {
                ObjectLayout *layout = object_method(op, OBJ(a));
                value = layout ? layout->target : NULL;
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
                PyObject **slot = object_field(op, OBJ(a), 0);
                if (!slot || !*slot)
                    goto leave;
                sp[-1] = PyStackRef_FromPyObjectNew(*slot);
                CLOSE(a);
            }
            NEXT();
        }
    handle_STORE_ATTR:
        {
            a = sp[-1];
            b = sp[-2];
            PyObject **slot = object_field(op, OBJ(a), 1);
            if (!slot)
                goto leave;
            PyObject *old = *slot;
            if (!old)
                _PyDictValues_AddToInsertionOrder(_PyObject_InlineValues(OBJ(a)),
                                                  slot - _PyObject_InlineValues(OBJ(a))->values);
            *slot = PyStackRef_AsPyObjectSteal(b);
            sp -= 2;
            PUBLISH();
            Py_XDECREF(old);
            CLOSE(a);
            NEXT();
        }
    handle_CALL:
        PUBLISH();
        {
            _PyStackRef *start = sp - arg - 2;
            int transferred = 0;
            value = object_call(state, ts, f, op->cache, start, arg, &transferred);
            sp = start;
            /* CPython keeps the operands alive for the duration of vectorcall. */
            f->stackpointer = sp;
            if (!transferred) {
                for (int i = arg + 1; i >= 0; i--)
                    PyStackRef_XCLOSE(start[i]);
            }
        finish_call:
            if (!value)
                goto leave;
            op++;
            if (_Py_atomic_load_uintptr_relaxed(&ts->eval_breaker) != entry_version || f->frame_obj) {
                *sp++ = PyStackRef_FromPyObjectSteal(value);
                goto leave;
            }
            if (op->op == RETURN_VALUE) {
                *result = value;
                status = 1;
                goto leave;
            }
            if (op->op == STORE_FAST) {
                a = f->localsplus[op->arg];
                f->localsplus[op->arg] = PyStackRef_FromPyObjectSteal(value);
                PUBLISH();
                PyStackRef_XCLOSE(a);
                NEXT();
            }
            *sp++ = PyStackRef_FromPyObjectSteal(value);
            PURE_DISPATCH();
        }
    handle_COPY:
        *sp = PyStackRef_DUP(sp[-arg]);
        sp++;
        PURE_NEXT();
    handle_SWAP:
        a = sp[-1];
        sp[-1] = sp[-arg];
        sp[-arg] = a;
        PURE_NEXT();
    handle_TO_BOOL:
    handle_UNARY_NOT:
        a = sp[-1];
        if (OBJ(a) != Py_True && OBJ(a) != Py_False) {
            if (op->op != TO_BOOL || !PyLong_CheckExact(OBJ(a)))
                goto leave;
            sp[-1] = _PyLong_IsZero((PyLongObject *)OBJ(a)) ? PyStackRef_False : PyStackRef_True;
            CLOSE(a);
            PURE_NEXT();
        }
        if (op->op == UNARY_NOT)
            sp[-1] = OBJ(a) == Py_True ? PyStackRef_False : PyStackRef_True;
        PURE_NEXT();
    handle_POP_JUMP_IF_FALSE:
    handle_POP_JUMP_IF_TRUE:
        a = sp[-1];
        if (OBJ(a) != Py_True && OBJ(a) != Py_False)
            goto leave;
        sp--;
        if ((OBJ(a) == Py_True) == (op->op == POP_JUMP_IF_TRUE)) {
            op = op->taken;
            PURE_DISPATCH();
        }
        PURE_NEXT();
    handle_POP_JUMP_IF_NONE:
    handle_POP_JUMP_IF_NOT_NONE:
        PUBLISH();
        {
            a = *--sp;
            int jump = (OBJ(a) == Py_None) == (op->op == POP_JUMP_IF_NONE);
            f->stackpointer = sp;
            CLOSE(a);
            if (jump) {
                op = op->taken;
                DISPATCH();
            }
            NEXT();
        }
    handle_JUMP_BACKWARD:
    handle_JUMP_FORWARD:
        op = op->taken;
        DISPATCH();
    handle_VALUE_COMPARE_BRANCH:
        {
            unsigned left = op->target & 15, right = op->target >> 4;
            ObjectOp *rhs = op + 1 + !!(left & VALUE_FIELD);
            PyObject *lhs_value = compare_value(op, left, f, code);
            if (!lhs_value)
                goto leave;
            PyObject *rhs_value = compare_value(rhs, right, f, code);
            if (!rhs_value)
                goto leave;
            ObjectOp *compare = rhs + 1 + !!(right & VALUE_FIELD);
            int truth = numeric_compare(compare->arg >> 5, lhs_value, rhs_value);
            if (truth < 0)
                goto leave;
            ObjectOp *branch = compare + 1;
            op = truth == (branch->op == POP_JUMP_IF_TRUE) ? branch->taken : branch->fallthrough;
            PURE_DISPATCH();
        }
    handle_COMPARE_OP:
        a = sp[-2];
        b = sp[-1];
        int truth = numeric_compare(arg >> 5, OBJ(a), OBJ(b));
        if (truth >= 0) {
            ObjectOp *branch = op + 1;
            if (branch->op == POP_JUMP_IF_TRUE || branch->op == POP_JUMP_IF_FALSE) {
                sp -= 2;
                f->stackpointer = sp;
                CLOSE(b);
                CLOSE(a);
                op = (!!truth == (branch->op == POP_JUMP_IF_TRUE)) ? branch->taken : branch->fallthrough;
                DISPATCH();
            }
            value = PyBool_FromLong(truth);
        } else if (PyLong_CheckExact(OBJ(a)) && PyLong_CheckExact(OBJ(b))) {
            value = PyObject_RichCompare(OBJ(a), OBJ(b), arg >> 5);
        } else
            goto leave;
        goto binary_result;
    handle_BINARY_OP:
        PUBLISH();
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
        NEXT();
    handle_ACCUMULATE_PAIR:
        {
            PyObject *x = OBJ(sp[-3]), *y = OBJ(sp[-2]), *z = OBJ(sp[-1]);
            if (PyLong_CheckExact(x) && PyLong_CheckExact(y) && PyLong_CheckExact(z) &&
                PyUnstable_Long_IsCompact((PyLongObject *)x) && PyUnstable_Long_IsCompact((PyLongObject *)y) &&
                PyUnstable_Long_IsCompact((PyLongObject *)z)) {
                /* Three signed one-digit longs fit in 64 bits for x + y*z. */
                int64_t a = PyUnstable_Long_CompactValue((PyLongObject *)x);
                int64_t b = PyUnstable_Long_CompactValue((PyLongObject *)y);
                int64_t c = PyUnstable_Long_CompactValue((PyLongObject *)z);
                value = PyLong_FromLongLong(a + (arg == NB_ADD ? b + c : b * c));
            } else if (PyFloat_CheckExact(x) && PyFloat_CheckExact(y) && PyFloat_CheckExact(z)) {
                double b = PyFloat_AS_DOUBLE(y), c = PyFloat_AS_DOUBLE(z);
                /* Python rounds the inner operation separately, including on FMA targets. */
                volatile double inner = arg == NB_ADD ? b + c : b * c;
                value = PyFloat_FromDouble(PyFloat_AS_DOUBLE(x) + inner);
            } else
                goto handle_BINARY_OP;
            if (!value)
                goto leave;
            CLOSE(sp[-1]);
            CLOSE(sp[-2]);
            CLOSE(sp[-3]);
            sp -= 2;
            sp[-1] = PyStackRef_FromPyObjectSteal(value);
            op += 2;
            DISPATCH();
        }
    handle_BUILD_TUPLE:
        PUBLISH();
        value = PyTuple_New(arg);
        if (!value)
            goto leave;
        sp -= arg;
        for (int i = 0; i < arg; i++)
            PyTuple_SET_ITEM(value, i, PyStackRef_AsPyObjectSteal(sp[i]));
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        NEXT();
    handle_BUILD_MAP:
        PUBLISH();
        value = PyDict_New();
        if (!value)
            goto leave;
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        NEXT();
    handle_STREAM_ROW:
        {
            /* The iterator remains live on the frame. A miss leaves this row
             * above it, ready for CPython to execute UNPACK_SEQUENCE once. */
            a = sp[-1];
            PyObject *row = OBJ(a);
            if (!plain_rows(row) || PySequence_Fast_GET_SIZE(row) != 3)
                goto leave;
            PyObject **fields = PySequence_Fast_ITEMS(row);
            if (!PyUnicode_CheckExact(fields[0]) || !PyUnicode_CheckExact(fields[1]) ||
                !PyUnicode_CheckExact(fields[2]) || PyStackRef_IsNullOrInt(f->localsplus[1]) ||
                !PyUnicode_CheckExact(OBJ(f->localsplus[1])))
                goto leave;
            int match = PyUnicode_Equal(fields[1], OBJ(f->localsplus[1]));
            if (match < 0)
                goto leave;
            if (match) {
                int64_t amount;
                if (!decimal_word(fields[2], &amount) ||
                    object_global(op->taken->cache, f, op->taken->name) != (PyObject *)&PyLong_Type)
                    goto leave;
                if (PyStackRef_IsNullOrInt(f->localsplus[2]) || !PyDict_CheckExact(OBJ(f->localsplus[2])))
                    goto leave;
                PyObject *totals = OBJ(f->localsplus[2]);
                PyObject *prev = PyDict_GetItemWithError(totals, fields[0]);
                if (!prev && PyErr_Occurred())
                    goto leave;
                if (prev) {
                    int overflow;
                    if (!PyLong_CheckExact(prev))
                        goto leave;
                    int64_t prior = PyLong_AsLongLongAndOverflow(prev, &overflow);
                    if (overflow || __builtin_add_overflow(prior, amount, &amount))
                        goto leave;
                }
                PyObject *number = PyLong_FromLongLong(amount);
                if (!number)
                    goto leave;
                int ok = PyDict_SetItem(totals, fields[0], number);
                Py_DECREF(number);
                if (ok < 0)
                    goto leave;
            }
            /* Only exact strings were ever installed here. Replacing the
             * last row cannot execute Python. Keep real locals for __next__. */
            int move = PyList_CheckExact(row) && PyUnstable_Object_IsUniquelyReferenced(row);
            _PyStackRef old[3];
            for (int i = 0; i < 3; i++) {
                old[i] = f->localsplus[3 + i];
                f->localsplus[3 + i] = move ? PyStackRef_FromPyObjectSteal(fields[i])
                                              : PyStackRef_FromPyObjectNew(fields[i]);
            }
            /* The sole owner drops the list below. Its three owned entries
             * now belong to the locals, so list_dealloc has no items to close. */
            if (move)
                Py_SET_SIZE(row, 0);
            if (state->diag.active) {
                state->diag.stream_rows++;
                if (move)
                    state->diag.moved_fields += 3;
            }
            sp--;
            PUBLISH();
            CLOSE(a);
            for (int i = 0; i < 3; i++)
                PyStackRef_XCLOSE(old[i]);
            op--; /* FOR_ITER, including its event check */
            DISPATCH();
        }
    handle_UNPACK_SEQUENCE:
        a = sp[-1];
        value = OBJ(a);
        if (!PyTuple_CheckExact(value) || PyTuple_GET_SIZE(value) != arg)
            goto leave;
        sp--;
        for (int i = arg; i > 0; i--)
            OP_PUSH(PyTuple_GET_ITEM(value, i - 1));
        PUBLISH();
        CLOSE(a);
        NEXT();
    handle_STORE_FAST_STORE_FAST:
        /* Both inputs are owned after unpacking. A finalizer may inspect
         * locals between the two assignments, as in the original opcode. */
        a = *--sp;
        PUBLISH();
        {
            _PyStackRef old = f->localsplus[arg >> 4];
            f->localsplus[arg >> 4] = a;
            PyStackRef_XCLOSE(old);
            sp = f->stackpointer;
            b = *--sp;
            f->stackpointer = sp;
            old = f->localsplus[arg & 15];
            f->localsplus[arg & 15] = b;
            PyStackRef_XCLOSE(old);
        }
        NEXT();
    handle_BUILD_LIST:
        PUBLISH();
        if (arg != 1)
            goto leave;
        value = PyList_New(1);
        if (!value)
            goto leave;
        PyList_SET_ITEM(value, 0, PyStackRef_AsPyObjectSteal(sp[-1]));
        sp[-1] = PyStackRef_FromPyObjectSteal(value);
        NEXT();
    handle_STORE_SUBSCR:
        PUBLISH();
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
            NEXT();
        }
    handle_GET_ITER:
        PUBLISH();
        a = sp[-1];
        if (PyTuple_CheckExact(OBJ(a)) || PyList_CheckExact(OBJ(a))) {
            /* Match CPython's virtual iterator stack, so a side exit during
             * the body can continue at the next element without allocation. */
            *sp++ = PyStackRef_TagInt(0);
            NEXT();
        }
        if (p->grouped && Py_TYPE(OBJ(a))->tp_iter == PyObject_SelfIter &&
            !Py_TYPE(OBJ(a))->_tp_iteritem) {
            *sp++ = PyStackRef_NULL;
            NEXT();
        }
        if (Py_TYPE(OBJ(a)) != &PyRange_Type)
            goto leave;
        value = PyObject_GetIter(OBJ(a));
        if (!value)
            goto leave;
        sp[-1] = PyStackRef_FromPyObjectSteal(value);
        *sp++ = PyStackRef_NULL;
        f->stackpointer = sp;
        CLOSE(a);
        NEXT();
    handle_FOR_ITER:
        PUBLISH();
        if (PyStackRef_IsTaggedInt(sp[-1])) {
            PyObject *seq = OBJ(sp[-2]);
            Py_ssize_t i = PyStackRef_UntagInt(sp[-1]);
            /* A callback in the body may have resized a list. */
            if (i >= Py_SIZE(seq)) {
                op = op->taken + 1;
                DISPATCH();
            }
            value = PySequence_Fast_GET_ITEM(seq, i);
            sp[-1] = PyStackRef_IncrementTaggedIntNoOverflow(sp[-1]);
            OP_PUSH(value);
            NEXT();
        }
        if (!PyStackRef_IsNull(sp[-1]) ||
            (Py_TYPE(OBJ(sp[-2])) != &PyRangeIter_Type && !(p->grouped && PyIter_Check(OBJ(sp[-2])))))
            goto leave;
        value = PyIter_Next(OBJ(sp[-2]));
        if (!value) {
            if (PyErr_Occurred())
                goto leave;
            op = op->taken + 1; /* skip END_FOR, execute POP_ITER */
            DISPATCH();
        }
        *sp++ = PyStackRef_FromPyObjectSteal(value);
        NEXT();
    handle_POP_ITER:
        PUBLISH();
        a = sp[-2];
        sp -= 2;
        f->stackpointer = sp;
        CLOSE(a);
        NEXT();
    handle_POP_TOP:
        PUBLISH();
        a = *--sp;
        f->stackpointer = sp;
        /* An early return from FOR_ITER discards its nullable index. */
        PyStackRef_XCLOSE(a);
        NEXT();
    handle_NOP:
    handle_NOT_TAKEN:
        PURE_NEXT();
    handle_RETURN_VALUE:
        *result = PyStackRef_AsPyObjectSteal(*--sp);
        status = 1;
        goto leave;
    handle_unimplemented:
        goto leave;
leave:
    if (!status && state->diag.active && !PyErr_Occurred()) {
        state->diag.exits[op->original_opcode]++;
        if (op->original_opcode == BINARY_OP && op->arg <= NB_OPARG_LAST)
            state->diag.binary_exits[op->arg]++;
    }
    f->instr_ptr = bytecode + op->offset;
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
#undef PURE_NEXT
#undef PURE_DISPATCH
#undef DISPATCH
#undef NEXT
#undef PUBLISH
#undef CLOSE
}
