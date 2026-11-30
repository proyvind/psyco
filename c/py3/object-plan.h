/* Decode canonical 3.15 bytecode once. An edge points to the first code unit
 * of its destination, including EXTENDED_ARG. Every side exit carries the
 * original offset and an ordinary interpreter operand stack. */
#include "internal/pycore_opcode_metadata.h"

typedef struct {
    unsigned int version, keys;
    Py_ssize_t index;
    PyObject *target;
} ObjectLayout;

typedef struct {
    union {
        ObjectLayout layouts[4];
        struct {
            unsigned int version;
            Py_ssize_t index;
            int marker;
        } global;
        struct {
            uint32_t version;
            struct CodeState *state;
        } call;
    };
    unsigned int next_layout;
} ObjectSite;

typedef struct {
    uint16_t offset, target, arg, site;
    uint16_t op;
    const void *handler;
} ObjectOp;

typedef struct {
    unsigned int count;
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
    LOCAL_FIELD = 256,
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
    WALK_FIELD
};

static void fuse_objects(ObjectPlan *p)
{
    for (unsigned i = 0; i + 1 < p->count; i++) {
        ObjectOp *op = p->ops + i;
        int next = op[1].op;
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
                op->op = LOCAL_FIELD_STORE;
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
    int pending = 1;
    work[0] = 0;
    while (pending) {
        unsigned i = work[--pending];
        ObjectOp *op = p->ops + i;
        int depth = depths[i], need = 0;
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
    return 1;
}

static ObjectPlan *compile_objects(PyCodeObject *code)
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
    uint16_t positions[1024];
    ObjectPlan *p = NULL;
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
        ObjectOp in = {.op = op, .arg = arg, .offset = start};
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
    fuse_objects(p);
    p->sites = PyMem_Calloc(sites, sizeof(ObjectSite));
    if (!p->sites) {
        PyErr_NoMemory();
        goto reject;
    }
    for (int i = 0; i < count; i++) {
        ObjectOp *op = &p->ops[i];
        if (op->op == LOAD_GLOBAL || op->op == GLOBAL_BOOL_BRANCH || op->op == CHECK_INSTANCE) {
            PyObject *name = PyTuple_GET_ITEM(code->co_names, op->arg >> 1);
            p->sites[op->site].global.marker = PyUnicode_CompareWithASCIIString(name, "__in_psyco__") == 0;
        }
    }
    Py_DECREF(bytes);
    ObjectPlan *small = PyMem_Realloc(p, sizeof(*p) + count * sizeof(ObjectOp));
    return small ? small : p;
reject:
    free_objects(p);
    Py_DECREF(bytes);
    return NULL;
}
