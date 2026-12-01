/* Decode canonical 3.15 bytecode once. An edge points to the first code unit
 * of its destination, including EXTENDED_ARG. Every side exit carries the
 * original offset and an ordinary interpreter operand stack. */
#include "internal/pycore_opcode_metadata.h"

typedef struct {
    unsigned int version, keys;
    uint32_t values_offset;
    unsigned way;
    union {
        Py_ssize_t index;
        PyObject *target;
    };
} ObjectLayout;

typedef struct {
    uint32_t version;
    int nargs;
    struct CodeState *state;
    FieldLayout *fields;
} ObjectCallTarget;

typedef struct {
    unsigned versions[4], next_layout;
    union {
        ObjectLayout layouts[4];
        struct {
            unsigned int version, builtin_version;
            Py_ssize_t index, builtin_index;
            PyObject **slot, **builtin_slot;
            int marker;
        } global;
        ObjectCallTarget calls[4];
    };
} ObjectSite;

typedef struct ObjectOp {
    uint16_t offset, target, arg, site;
    uint16_t op, fall;
    uint8_t original_opcode, dot_index;
    const void *handler;
    struct ObjectOp *fallthrough, *taken;
    ObjectSite *cache;
    union {
        ObjectLayout primary;
        /* The first LOAD_FAST of a dot product owns the guards for all terms. */
        struct {
            unsigned left_version, right_version;
            uint8_t left_max, right_max;
        } dot;
    };
    PyObject *name; /* Borrowed from the owning code object. */
} ObjectOp;

enum { MAX_PROJECTED_FIELDS = 4 };
enum { DIRECT_NONE, DIRECT_TUPLE, DIRECT_FIELDS, DIRECT_METHOD_ARITHMETIC, DIRECT_DOT };
typedef struct {
    uint32_t version;
    /* Negative entries address inline dictionary values; other entries
     * are validated byte offsets of ordinary Python __slots__. */
    Py_ssize_t offsets[MAX_PROJECTED_FIELDS];
} ProjectionLayout;

typedef struct {
    unsigned int count, projected, direct_return, uses_marker, grouped;
    uint16_t operand_local; /* One plus the RHS argument index, or zero for a constant. */
    PyObject *operand_constant; /* Borrowed from co_consts or immortal. */
    ProjectionLayout projection;
    ObjectSite *sites;
    ObjectOp ops[];
} ObjectPlan;

static void free_objects(ObjectPlan *p)
{
    if (p) {
        PyMem_Free(p->sites);
        PyMem_Free(p);
    }
}

/* Fusions leave the inner instructions available as independent branch
 * targets. A failed guard can therefore resume before the first side effect. */
enum {
    PYTHON_EXIT = 256,
    STREAM_ROW,
    FIELD_ARITHMETIC,
    FIELD_DOT,
    LOCAL_FIELD,
    LOCAL_METHOD,
    LOCAL_CALL0,
    LOCAL_NONE_BRANCH,
    GLOBAL_BOOL_BRANCH,
    LOCAL_COPY,
    LOCAL_FIELD_STORE,
    LOCAL_FIELD_NONE_BRANCH,
    SET_CONSTANT_FIELD,
    SET_LOCAL_FIELD,
    CHECK_INSTANCE,
    WALK_FIELD,
    LOCAL_ARG_METHOD,
    LOCAL_PAIR_METHOD,
    LOCAL_PAIR_FIELD_METHOD,
    STACK_TO_LOCAL_FIELD,
    FIELD_TO_FIELD,
    UPDATE_LOCAL_FIELD,
    UPDATE_GLOBAL_FIELD,
    LOCAL_FIELD_ARG_METHOD,
    GLOBAL_ARG_METHOD,
    VALUE_COMPARE_BRANCH,
    LOCAL_FIELD_STORE_TEST,
    ACCUMULATE_PAIR
};

enum { VALUE_LOCAL = 1, VALUE_GLOBAL, VALUE_INT, VALUE_CONST, VALUE_FIELD = 8 };

static unsigned compare_source(const ObjectOp *op, unsigned left)
{
    unsigned kind;
    switch (op->op) {
    case LOAD_FAST_BORROW:
        kind = VALUE_LOCAL;
        break;
    case LOAD_GLOBAL:
        if (op->arg & 1)
            return 0;
        kind = VALUE_GLOBAL;
        break;
    case LOAD_SMALL_INT:
        kind = VALUE_INT;
        break;
    case LOAD_CONST:
        kind = VALUE_CONST;
        break;
    default:
        return 0;
    }
    if (left > 1 && op[1].op == LOAD_ATTR && !(op[1].arg & 1))
        kind |= VALUE_FIELD;
    return kind;
}

static int field_product(const ObjectOp *op, unsigned count)
{
    return count >= 5 && op[0].op == LOAD_FAST_BORROW && op[1].op == LOAD_ATTR && !(op[1].arg & 1) &&
           op[2].op == LOAD_FAST_BORROW && op[3].op == LOAD_ATTR && !(op[3].arg & 1) &&
           op[4].op == BINARY_OP && op[4].arg == NB_MULTIPLY;
}

static void fuse_objects(ObjectPlan *p)
{
    for (unsigned i = 0; i + 1 < p->count; i++) {
        ObjectOp *op = p->ops + i;
        int next = op[1].op;
        if (op->op == BINARY_OP && (op->arg == NB_ADD || op->arg == NB_MULTIPLY) &&
            next == BINARY_OP && (op[1].arg == NB_ADD || op[1].arg == NB_INPLACE_ADD)) {
            op->op = ACCUMULATE_PAIR;
            continue;
        }
        if ((op->op == LOAD_FAST_BORROW || (op->op == LOAD_GLOBAL && !(op->arg & 1))) && i + 6 < p->count &&
            next == COPY && op[1].arg == 1 && op[2].op == LOAD_ATTR && !(op[2].arg & 1) &&
            op[3].op == LOAD_SMALL_INT && op[4].op == BINARY_OP && op[5].op == SWAP && op[5].arg == 2 &&
            op[6].op == STORE_ATTR && op[6].arg == (op[2].arg >> 1) &&
            (op[4].arg == NB_INPLACE_ADD || op[4].arg == NB_INPLACE_SUBTRACT ||
             (op[4].arg == NB_INPLACE_FLOOR_DIVIDE && op[3].arg == 2))) {
            op->op = op->op == LOAD_GLOBAL ? UPDATE_GLOBAL_FIELD : UPDATE_LOCAL_FIELD;
            continue;
        }
        if (field_product(op, p->count - i)) {
            unsigned end = i + 5;
            while (end + 6 <= p->count && field_product(p->ops + end, 5) &&
                   p->ops[end].arg == op->arg && p->ops[end + 2].arg == op[2].arg &&
                   p->ops[end + 5].op == BINARY_OP && p->ops[end + 5].arg == NB_ADD)
                end += 6;
            if (end > i + 5) {
                op->op = FIELD_DOT;
                op->target = end;
                i = end - 1;
                continue;
            }
        }
        if (i + 4 < p->count && op->op == LOAD_FAST_BORROW && next == LOAD_ATTR && !(op[1].arg & 1) &&
            op[2].op == LOAD_FAST_BORROW && op[2].arg == op->arg &&
            op[3].op == LOAD_ATTR && !(op[3].arg & 1) && op[4].op == BINARY_OP &&
            (op[4].arg == NB_ADD || op[4].arg == NB_SUBTRACT || op[4].arg == NB_MULTIPLY)) {
            op->op = FIELD_ARITHMETIC;
            continue;
        }
        /* A guarded comparison can consume both operands without ever
         * publishing temporary owned references on the Python stack. */
        unsigned left = compare_source(op, p->count - i);
        unsigned j = i + 1 + !!(left & VALUE_FIELD);
        if (left && j < p->count) {
            unsigned right = compare_source(p->ops + j, p->count - j);
            unsigned k = j + 1 + !!(right & VALUE_FIELD);
            if (right && k + 1 < p->count && p->ops[k].op == COMPARE_OP &&
                (p->ops[k + 1].op == POP_JUMP_IF_TRUE || p->ops[k + 1].op == POP_JUMP_IF_FALSE)) {
                op->op = VALUE_COMPARE_BRANCH;
                op->target = left | (right << 4);
                continue;
            }
        }
        /* while node is not None: previous = node; node = previous.link */
        if (i + 8 < p->count && op->op == LOAD_FAST_BORROW && next == POP_JUMP_IF_NONE &&
            op[1].target == i + 9 && op[2].op == NOT_TAKEN && op[3].op == LOAD_FAST &&
            op[3].arg == op->arg && op[4].op == STORE_FAST && op[4].arg != op->arg &&
            op[5].op == LOAD_FAST_BORROW && op[5].arg == op[4].arg && op[6].op == LOAD_ATTR &&
            !(op[6].arg & 1) && op[7].op == STORE_FAST && op[7].arg == op->arg &&
            op[8].op == JUMP_BACKWARD && op[8].target == i) {
            op->op = WALK_FIELD;
            continue;
        }
        if (op->op == LOAD_GLOBAL && (op->arg & 1) && i + 5 < p->count && next == LOAD_FAST_BORROW &&
            op[2].op == LOAD_GLOBAL && !(op[2].arg & 1) && op[3].op == CALL && op[3].arg == 2 &&
            op[4].op == TO_BOOL && op[5].op == POP_JUMP_IF_TRUE) {
            op->op = CHECK_INSTANCE;
            continue;
        }
        if ((op->op == LOAD_COMMON_CONSTANT || op->op == LOAD_SMALL_INT || op->op == LOAD_CONST) &&
            next == LOAD_FAST_BORROW && i + 2 < p->count && op[2].op == STORE_ATTR) {
            /* Save the literal source separately from the fused opcode. */
            op->target = op->op;
            op->op = SET_CONSTANT_FIELD;
            continue;
        }
        if (op->op == LOAD_FAST_BORROW_LOAD_FAST_BORROW && next == STORE_ATTR) {
            op->op = SET_LOCAL_FIELD;
            continue;
        }
        if (op->op == LOAD_FAST_BORROW && next == STORE_ATTR) {
            op->op = STACK_TO_LOCAL_FIELD;
            continue;
        }
        if (op->op == LOAD_FAST_BORROW && next == LOAD_ATTR && i + 3 < p->count) {
            if (!(op[1].arg & 1) && op[2].op == LOAD_FAST_BORROW && op[3].op == STORE_ATTR) {
                op->op = FIELD_TO_FIELD;
                continue;
            }
            if (op[1].arg & 1) {
                if (op[2].op == LOAD_GLOBAL && !(op[2].arg & 1) && op[3].op == CALL && op[3].arg == 1) {
                    op->op = GLOBAL_ARG_METHOD;
                    continue;
                }
                if (i + 4 < p->count && op[2].op == LOAD_FAST_BORROW && op[3].op == LOAD_ATTR &&
                    !(op[3].arg & 1) && op[4].op == CALL && op[4].arg == 1) {
                    op->op = LOCAL_FIELD_ARG_METHOD;
                    continue;
                }
                if (op[2].op == LOAD_FAST_BORROW && op[3].op == CALL && op[3].arg == 1) {
                    op->op = LOCAL_ARG_METHOD;
                    continue;
                }
                if (op[2].op == LOAD_FAST_BORROW_LOAD_FAST_BORROW) {
                    if (op[3].op == CALL && op[3].arg == 2) {
                        op->op = LOCAL_PAIR_METHOD;
                        continue;
                    }
                    if (i + 4 < p->count && op[3].op == LOAD_ATTR && !(op[3].arg & 1) && op[4].op == CALL &&
                        op[4].arg == 2) {
                        op->op = LOCAL_PAIR_FIELD_METHOD;
                        continue;
                    }
                }
            }
        }
        if (op->op == LOAD_FAST && next == STORE_FAST) {
            op->op = LOCAL_COPY;
        } else if (op->op == LOAD_FAST_BORROW) {
            if (next == POP_JUMP_IF_NONE || next == POP_JUMP_IF_NOT_NONE)
                op->op = LOCAL_NONE_BRANCH;
            if (next != LOAD_ATTR)
                continue;
            if (op[1].arg & 1) {
                op->op = i + 2 < p->count && op[2].op == CALL && !op[2].arg ? LOCAL_CALL0 : LOCAL_METHOD;
            } else if (i + 2 < p->count && op[2].op == STORE_FAST) {
                op->op = i + 4 < p->count && op[3].op == LOAD_FAST_BORROW && op[3].arg == op[2].arg &&
                                 (op[4].op == POP_JUMP_IF_NONE || op[4].op == POP_JUMP_IF_NOT_NONE)
                             ? LOCAL_FIELD_STORE_TEST
                             : LOCAL_FIELD_STORE;
            } else if (i + 2 < p->count &&
                       (op[2].op == POP_JUMP_IF_NONE || op[2].op == POP_JUMP_IF_NOT_NONE)) {
                op->op = LOCAL_FIELD_NONE_BRANCH;
            } else {
                op->op = LOCAL_FIELD;
            }
        } else if (op->op == LOAD_GLOBAL && !(op->arg & 1) && next == TO_BOOL && i + 2 < p->count &&
                   (op[2].op == POP_JUMP_IF_TRUE || op[2].op == POP_JUMP_IF_FALSE)) {
            op->op = GLOBAL_BOOL_BRANCH;
        }
    }
}

/* Check both edges and the operand depth before fusing instructions. CPython's
 * FOR_ITER skips END_FOR on exhaustion and leaves the iterator pair for POP_ITER. */
static int verify_objects(ObjectPlan *p, int capacity)
{
    int16_t depths[1024];
    uint16_t work[1024];
    if (capacity < 0 || capacity > 1024)
        return 0;
    memset(depths, 0xff, p->count * sizeof(*depths));
    depths[0] = 0;
    int pending = 1, has_exit = 0, has_return = 0;
    work[0] = 0;
    while (pending) {
        unsigned i = work[--pending];
        ObjectOp *op = p->ops + i;
        int depth = depths[i], need = 0;
        if (op->op == PYTHON_EXIT) {
            has_exit = 1;
            continue;
        }
        switch (op->op) {
        case LOAD_ATTR:
        case TO_BOOL:
        case UNARY_NOT:
        case STORE_FAST:
        case GET_ITER:
        case POP_TOP:
        case RETURN_VALUE:
        case END_FOR:
        case POP_JUMP_IF_TRUE:
        case POP_JUMP_IF_FALSE:
        case POP_JUMP_IF_NONE:
        case POP_JUMP_IF_NOT_NONE:
            need = 1;
            break;
        case STORE_ATTR:
        case BINARY_OP:
        case COMPARE_OP:
        case POP_ITER:
        case FOR_ITER:
            need = 2;
            break;
        case STORE_SUBSCR:
            need = 3;
            break;
        case STORE_FAST_STORE_FAST:
            need = 2;
            break;
        case UNPACK_SEQUENCE:
            need = 1;
            break;
        case BUILD_TUPLE:
        case BUILD_LIST:
        case RAISE_VARARGS:
            need = op->arg;
            break;
        case CALL:
            need = op->arg + 2;
            break;
        case COPY:
        case SWAP:
            if (!op->arg)
                return 0;
            need = op->arg;
            break;
        }
        if (depth < need)
            return 0;
        if (op->op == RETURN_VALUE) {
            has_return = 1;
            if (depth != 1)
                return 0;
            continue;
        }
        if (op->op == RAISE_VARARGS)
            continue;
        unsigned edges[2] = {i + 1, op->target};
        int output[2] = {depth + PyCompile_OpcodeStackEffectWithJump(op->op, op->arg, 0), 0};
        int n = 1;
        switch (op->op) {
        case JUMP_BACKWARD:
        case JUMP_FORWARD:
            edges[0] = op->target;
            break;
        case FOR_ITER:
            edges[1]++;
            output[1] = depth;
            n = 2;
            break;
        case POP_JUMP_IF_TRUE:
        case POP_JUMP_IF_FALSE:
        case POP_JUMP_IF_NONE:
        case POP_JUMP_IF_NOT_NONE:
            output[1] = output[0];
            n = 2;
            break;
        }
        for (int j = 0; j < n; j++) {
            unsigned dest = edges[j];
            int out = output[j];
            if (dest >= p->count || out < 0 || out > capacity)
                return 0;
            if (depths[dest] < 0) {
                depths[dest] = out;
                work[pending++] = dest;
            } else if (depths[dest] != out)
                return 0;
        }
    }
    return !has_exit || has_return;
}

static ObjectPlan *compile_objects(PyCodeObject *code, int grouped)
{
    if (!(code->co_flags & CO_OPTIMIZED) ||
        code->co_flags & (CO_GENERATOR | CO_COROUTINE | CO_ASYNC_GENERATOR) ||
        code->co_nlocalsplus != code->co_nlocals || PyBytes_GET_SIZE(code->co_exceptiontable) ||
        !PyTuple_GET_SIZE(code->co_names) || Py_SIZE(code) > 1024)
        return NULL;
    PyObject *bytes = PyCode_GetCode(code);
    if (!bytes)
        return NULL;
    const unsigned char *b = (const unsigned char *)PyBytes_AS_STRING(bytes);
    int units = (int)(PyBytes_GET_SIZE(bytes) / 2), count = 0, attrs = 0, sites = 0;
    int tuple_ops = 0, unpacks_method = 0;
    uint16_t positions[1024];
    ObjectPlan *p = NULL;
    if (grouped && (code->co_argcount != 2 || code->co_nlocals != 6))
        goto reject;
    if (units < 3 || units > 1024 || b[0] != RESUME || b[1])
        goto reject;
    p = PyMem_Calloc(1, sizeof(*p) + units * sizeof(ObjectOp));
    if (!p) {
        PyErr_NoMemory();
        goto reject;
    }
    ObjectOp *decoded = p->ops;
    memset(positions, 0xff, units * sizeof(*positions));
    for (int i = 0; i < units;) {
        int start = i, op = b[2 * i], arg = b[2 * i + 1];
        if (op == EXTENDED_ARG) {
            if (++i >= units)
                goto reject;
            op = b[2 * i];
            arg = (arg << 8) | b[2 * i + 1];
        }
        int next = i + 1 + _PyOpcode_Caches[op];
        if (next > units)
            goto reject;
        ObjectOp in = {.op = op, .original_opcode = op, .arg = arg, .offset = start};
        switch (op) {
        case LOAD_ATTR:
        case STORE_ATTR:
            attrs++;
            if ((op == LOAD_ATTR ? arg >> 1 : arg) >= PyTuple_GET_SIZE(code->co_names))
                goto reject;
            break;
        case LOAD_GLOBAL:
            if ((arg >> 1) >= PyTuple_GET_SIZE(code->co_names))
                goto reject;
            break;
        case LOAD_FAST:
        case LOAD_FAST_BORROW:
        case STORE_FAST:
            if (arg >= code->co_nlocals)
                goto reject;
            break;
        case STORE_FAST_STORE_FAST:
            tuple_ops = 1;
            /* fall through */
        case LOAD_FAST_BORROW_LOAD_FAST_BORROW:
            if ((arg >> 4) >= code->co_nlocals || (arg & 15) >= code->co_nlocals)
                goto reject;
            break;
        case LOAD_SMALL_INT:
            if (arg >= 256)
                goto reject;
            break;
        case LOAD_CONST:
            if (arg >= PyTuple_GET_SIZE(code->co_consts))
                goto reject;
            break;
        case LOAD_COMMON_CONSTANT:
            if (arg >= NUM_COMMON_CONSTANTS)
                goto reject;
            break;
        case BUILD_TUPLE:
        case UNPACK_SEQUENCE:
            tuple_ops = 1;
            if (op == UNPACK_SEQUENCE && count >= 3 && decoded[count - 1].op == CALL &&
                !decoded[count - 1].arg && decoded[count - 2].op == LOAD_ATTR &&
                (decoded[count - 2].arg & 1) && decoded[count - 3].op == LOAD_FAST_BORROW)
                unpacks_method = 1;
            if (arg < 2 || arg > MAX_PROJECTED_FIELDS)
                goto reject;
            break;
        case CALL:
            if (arg > 12)
                goto reject;
            break;
        case COMPARE_OP:
            if ((arg >> 5) > Py_GE)
                goto reject;
            break;
        case POP_JUMP_IF_NONE:
        case POP_JUMP_IF_NOT_NONE:
        case POP_JUMP_IF_FALSE:
        case POP_JUMP_IF_TRUE:
        case FOR_ITER:
        case JUMP_FORWARD:
            if (next + arg >= units)
                goto reject;
            in.target = next + arg;
            break;
        case JUMP_BACKWARD:
            if (arg > next)
                goto reject;
            in.target = next - arg;
            break;
        case RESUME:
            if (i != 0)
                goto reject;
            break;
        case NOP:
        case NOT_TAKEN:
        case TO_BOOL:
        case UNARY_NOT:
        case BINARY_OP:
        case RETURN_VALUE:
        case POP_TOP:
        case COPY:
        case SWAP:
        case GET_ITER:
        case END_FOR:
        case POP_ITER:
        case STORE_SUBSCR:
        case BUILD_LIST:
        case RAISE_VARARGS:
            break;
        case BUILD_MAP:
            if (!grouped || arg)
                in.op = PYTHON_EXIT;
            break;
        case FORMAT_SIMPLE:
        case FORMAT_WITH_SPEC:
        case CONVERT_VALUE:
        case BUILD_STRING:
        case BUILD_SET:
        case BINARY_SLICE:
            /* The interpreter consumes this instruction's original operands.
             * Its successor is never entered from the native side exit. */
            in.op = PYTHON_EXIT;
            break;
        default:
            goto reject;
        }
        if (op == LOAD_ATTR || op == STORE_ATTR || op == CALL || op == LOAD_GLOBAL)
            in.site = sites++;
        positions[start] = count;
        decoded[count++] = in;
        i = next;
    }
    if (!attrs || decoded[count - 1].op != RETURN_VALUE)
        goto reject;
    p->count = count;
    for (int i = 0; i < count; i++) {
        ObjectOp in = decoded[i];
        in.target = positions[in.target];
        if (in.target == UINT16_MAX ||
            (in.op == FOR_ITER && (in.target + 1 >= count || decoded[in.target].op != END_FOR))) {
            goto reject;
        }
        p->ops[i] = in;
    }
    if (!verify_objects(p, code->co_stacksize))
        goto reject;

    /* Only skip forward edges: a loop backedge remains an event safepoint. */
    for (unsigned i = 0; i < p->count; i++) {
        unsigned dest = i + 1;
        for (unsigned steps = 0; dest < p->count && steps < p->count; steps++) {
            unsigned op = decoded[dest].op;
            if (op == NOT_TAKEN || op == NOP)
                dest++;
            else if (op == JUMP_FORWARD)
                dest = decoded[dest].target;
            else
                break;
        }
        decoded[i].fall = dest;
    }
    p->sites = PyMem_Calloc(sites, sizeof(ObjectSite));
    if (!p->sites) {
        PyErr_NoMemory();
        goto reject;
    }
    for (int i = 0; i < count; i++) {
        ObjectOp *op = &p->ops[i];
        op->cache = p->sites + op->site;
        if (op->op == LOAD_GLOBAL || op->op == LOAD_ATTR || op->op == STORE_ATTR)
            op->name = PyTuple_GET_ITEM(code->co_names, op->op == STORE_ATTR ? op->arg : op->arg >> 1);
        if (op->op == LOAD_GLOBAL) {
            PyObject *name = PyTuple_GET_ITEM(code->co_names, op->arg >> 1);
            p->sites[op->site].global.marker = PyUnicode_CompareWithASCIIString(name, "__in_psyco__") == 0;
            p->uses_marker |= p->sites[op->site].global.marker;
        }
    }
    /* Only a complete, straight-line accessor may lose its frame and tuple.
     * All fields use the sole argument and every read must succeed first. */
    unsigned n = decoded[count - 2].arg;
    if (code->co_argcount == 1 && !code->co_kwonlyargcount &&
        decoded[count - 2].op == BUILD_TUPLE && (unsigned)count == 2 * n + 3) {
        p->projected = n;
        for (unsigned i = 0; i < n; i++) {
            ObjectOp *read = decoded + 1 + 2 * i;
            if (read->op != LOAD_FAST_BORROW || read->arg ||
                read[1].op != LOAD_ATTR || (read[1].arg & 1))
                p->projected = 0;
        }
    }
    if (tuple_ops && !p->projected && !unpacks_method && !grouped)
        goto reject;
    /* A tiny consumer may return directly from vectorcall when both the
     * method and its two numeric fields are guarded. No local escapes. */
    if (count == 9 && unpacks_method && decoded[1].arg < code->co_argcount &&
        decoded[4].op == UNPACK_SEQUENCE && decoded[4].arg == 2 &&
        decoded[5].op == STORE_FAST_STORE_FAST && decoded[6].op == LOAD_FAST_BORROW_LOAD_FAST_BORROW &&
        decoded[5].arg == decoded[6].arg && (decoded[5].arg >> 4) != (decoded[5].arg & 15) &&
        (decoded[5].arg >> 4) >= code->co_argcount && (decoded[5].arg & 15) >= code->co_argcount &&
        !code->co_kwonlyargcount && !(code->co_flags & (CO_VARARGS | CO_VARKEYWORDS)) &&
        decoded[7].op == BINARY_OP && (decoded[7].arg == NB_ADD || decoded[7].arg == NB_SUBTRACT ||
                                        decoded[7].arg == NB_MULTIPLY))
        p->direct_return = DIRECT_TUPLE;
    if (grouped) {
        /* The frontend verified the whole grouped_rows template. Link the
         * row step to the actual FOR_ITER and global int lookup for this code. */
        ObjectOp *row = NULL, *integer = NULL;
        for (int i = 1; i + 2 < count; i++) {
            if (decoded[i-1].op == FOR_ITER && decoded[i].op == UNPACK_SEQUENCE && decoded[i].arg == 3 &&
                decoded[i+1].op == STORE_FAST_STORE_FAST && decoded[i+1].arg == 0x34 &&
                decoded[i+2].op == STORE_FAST && decoded[i+2].arg == 5)
                row = &decoded[i];
            if (decoded[i].op == LOAD_GLOBAL && PyUnicode_CompareWithASCIIString(decoded[i].name, "int") == 0)
                integer = &decoded[i];
        }
        if (!row || !integer)
            goto reject;
        row->op = STREAM_ROW;
        row->target = (uint16_t)(integer - decoded);
        p->grouped = 1;
    }
    fuse_objects(p);
    if (count == 7 && decoded[1].op == FIELD_ARITHMETIC && decoded[1].arg < code->co_argcount &&
        decoded[6].op == RETURN_VALUE)
        p->direct_return = DIRECT_FIELDS;
    int direct_signature = !code->co_kwonlyargcount && !(code->co_flags & (CO_VARARGS | CO_VARKEYWORDS)) &&
                           code->co_nlocals + code->co_stacksize < 48;
    if (direct_signature && decoded[1].op == FIELD_DOT && decoded[1].target == count - 1 &&
        decoded[1].arg < code->co_argcount && decoded[3].arg < code->co_argcount) {
        p->direct_return = DIRECT_DOT;
        p->operand_local = decoded[3].arg + 1;
    }
    if (direct_signature && count == 7 && decoded[1].op == LOCAL_CALL0 && decoded[1].arg < code->co_argcount &&
        decoded[5].op == BINARY_OP && (decoded[5].arg == NB_ADD || decoded[5].arg == NB_SUBTRACT ||
                                        decoded[5].arg == NB_MULTIPLY) && decoded[6].op == RETURN_VALUE) {
        ObjectOp *rhs = decoded + 4;
        if (rhs->op == LOAD_SMALL_INT)
            p->operand_constant = _PyLong_FromUnsignedChar((unsigned char)rhs->arg);
        else if (rhs->op == LOAD_CONST)
            p->operand_constant = PyTuple_GET_ITEM(code->co_consts, rhs->arg);
        else if (rhs->op == LOAD_FAST_BORROW && rhs->arg < code->co_argcount)
            p->operand_local = rhs->arg + 1;
        if (p->operand_constant || p->operand_local)
            p->direct_return = DIRECT_METHOD_ARITHMETIC;
    }
    Py_DECREF(bytes);
    ObjectPlan *small = PyMem_Realloc(p, sizeof(*p) + count * sizeof(ObjectOp));
    if (small)
        p = small;
    for (int i = 0; i < count; i++) {
        ObjectOp *op = &p->ops[i];
        op->fallthrough = p->ops + op->fall;
        switch (op->op) {
        case LOCAL_CALL0:
            op->target = i + 2;
            break;
        case LOCAL_ARG_METHOD:
        case LOCAL_PAIR_METHOD:
        case GLOBAL_ARG_METHOD:
            op->target = i + 3;
            break;
        case LOCAL_FIELD_ARG_METHOD:
        case LOCAL_PAIR_FIELD_METHOD:
            op->target = i + 4;
            break;
        }

        /* Literal fusions may use the target field to hold an opcode. */
        if (op->target < count)
            op->taken = p->ops + op->target;
    }
    return p;
reject:
    free_objects(p);
    Py_DECREF(bytes);
    return NULL;
}
