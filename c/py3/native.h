#include <stdint.h>
#include "cpu.h"
#include "simd.h"
#include <sys/mman.h>

typedef struct {
    const uintptr_t *events;
    uint32_t remaining;
} PollState;
typedef struct {
    int64_t value;
    uintptr_t owner;
} Slot;
#if defined(__x86_64__) || defined(__aarch64__)
#define INLINE_NATIVE 1
#include "asm.h"
_Static_assert(sizeof(Slot) == 16 && sizeof(long) == 8, "requires LP64");
typedef int (*NativeFn)(Slot *, Slot *, const Slot *, PollState *);
#else
#define INLINE_NATIVE 0
#include "portable.h"
typedef int (*NativeFn)(Machine *, const OpCall *);
#endif
typedef struct {
    int arg; /* -1 for an integer literal */
    int64_t literal;
} ByteOperand;

typedef struct {
    int ntests, comparison[2], direction, tuple_scale, masked_tests, count_matches;
    ByteOperand bounds[2], test_masks[2], mask, scale;
} ByteLoop;

enum { MAX_BYTE_ARGS = 8 };
typedef struct Program {
    struct Program *alternative;
    int floating;
#if !INLINE_NATIVE
    OpCall *calls;
#endif
#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
    int (*scalar)(int64_t, const Slot *, int64_t *);
    int add_scale;
    int (*binary_pair)(int64_t, int64_t, int64_t *);
#endif
    void *page;
    size_t bytes;
    int uses_marker;
    int reduction, iterable;
    enum { NO_BATCH, GROUPED_ROWS, FILTERED_BYTES, SCALED_TUPLE, BYTE_LOOP } batch;
    ByteLoop *byte_loop;
    PyObject *owners;
    Slot constants[];
} Program;

enum Operand { NONE, LOCAL, CONST_SLOT, STACK_SLOT, BRANCH };
enum Flow { NEXT, GO, CONDITIONAL, RETURN };
typedef struct {
    const char *name;
#if INLINE_NATIVE
    const unsigned char *begin, *end;
#else
    Helper helper;
#endif
    enum Operand operand;
    int required, delta;
    enum Flow flow;
} Op;
#if INLINE_NATIVE
#define OP(n, a, r, d, f) {#n, vm_##n##_start, vm_##n##_end, a, r, d, f}
#else
#define OP(n, a, r, d, f) {#n, h_##n, a, r, d, f}
#endif
#if INLINE_NATIVE
static const Op test_local = OP(test_local, LOCAL, 0, 0, NEXT);
static const Op compare_constant = OP(compare_constant, CONST_SLOT, 1, -1, NEXT);
static const Op compare_keep_right = OP(compare_keep_right, NONE, 2, -1, NEXT);
static const Op compare_flags = OP(compare_flags, NONE, 2, -2, NEXT);
#define FLAG_BRANCH(cc) OP(branch_##cc, BRANCH, 0, 0, CONDITIONAL)
static const Op if_zero = FLAG_BRANCH(eq), if_nonzero = FLAG_BRANCH(ne);
#define COMPARE_BRANCH(cc, inverse) {vm_##cc##_start, FLAG_BRANCH(cc), FLAG_BRANCH(inverse)}
static const struct {
    const unsigned char *compare;
    Op if_true, if_false;
} compare_branches[] = {
    COMPARE_BRANCH(eq, ne), COMPARE_BRANCH(ne, eq), COMPARE_BRANCH(lt, ge),
    COMPARE_BRANCH(ge, lt), COMPARE_BRANCH(le, gt), COMPARE_BRANCH(gt, le),
};
#undef COMPARE_BRANCH
#undef FLAG_BRANCH
#endif
#define B(n) OP(n, NONE, 2, -1, NEXT)
#define U(n) OP(n, NONE, 1, 0, NEXT)
#if INLINE_NATIVE
static const Op popcnt_op = U(popcnt);
#ifdef __x86_64__
static const Op lzcnt_op = U(lzcnt), blsr_op = U(blsr), blsi_op = U(blsi);
static const Op sarx_op = B(sarx), shlx_op = B(shlx);
#endif
#endif
static const Op ops[] = {OP(load, LOCAL, 0, 1, NEXT),
                         OP(store, LOCAL, 1, -1, NEXT),
                         OP(inc_local, LOCAL, 0, 0, NEXT),
                         OP(dec_local, LOCAL, 0, 0, NEXT),
                         OP(constant, CONST_SLOT, 0, 1, NEXT),
                         OP(copy, STACK_SLOT, 1, 1, NEXT),
                         OP(swap, STACK_SLOT, 1, 0, NEXT),
                         OP(drop, NONE, 1, -1, NEXT),
                         B(add),
                         B(sub),
                         B(mul),
                         B(bitand),
                         B(bitor),
                         B(bitxor),
                         B(rshift), B(lshift),
                         U(bit_count), U(bit_length), U(clear_low), U(isolate_low),
                         B(fadd),
                         B(fsub),
                         B(fmul),
                         B(fdiv),
                         U(fneg),
                         B(eq),
                         B(ne),
                         B(lt),
                         B(le),
                         B(gt),
                         B(ge),
                         U(neg),
                         U(inv),
                         U(truth),
                         U(lnot),
                         OP(poll, NONE, 0, 0, NEXT),
                         OP(jump, BRANCH, 0, 0, GO),
                         OP(jtrue, BRANCH, 1, -1, CONDITIONAL),
                         OP(jfalse, BRANCH, 1, -1, CONDITIONAL),
                         OP(ret, NONE, 1, -1, RETURN)};
#undef OP
#undef U
#undef B

typedef struct {
    const Op *op;
    int arg, depth;
    size_t offset;
} Instruction;

static void free_program(Program *p)
{
    if (!p)
        return;
    free_program(p->alternative);
    PyMem_Free(p->byte_loop);
    if (p->page)
        munmap(p->page, p->bytes);
#if !INLINE_NATIVE
    PyMem_Free(p->calls);
#endif
    Py_XDECREF(p->owners);
    PyMem_Free(p);
}

static int enter_edge(Instruction *ins, int *todo, int *n, int target, int count, int depth)
{
    if (target < 0 || target >= count)
        return 0;
    if (ins[target].depth >= 0)
        return ins[target].depth == depth;
    ins[target].depth = depth;
    todo[(*n)++] = target;
    return 1;
}

/* Verify all reachable stack heights and both successors before emitting.
 * Invalid or unsupported input always goes back to CPython. */
static int valid_graph(Instruction *ins, int count, int maxstack, int *todo)
{
    int n = 1;
    todo[0] = 0;
    ins[0].depth = 0;
    while (n) {
        int i = todo[--n];
        const Op *op = ins[i].op;
        int depth = ins[i].depth, next = depth + op->delta;
        if (depth < op->required || next > maxstack ||
            (op->operand == STACK_SLOT && ins[i].arg > depth))
            return 0;
        if (op->flow == RETURN)
            continue;
        if (op->flow != GO && !enter_edge(ins, todo, &n, i + 1, count, next))
            return 0;
        if (op->operand == BRANCH && !enter_edge(ins, todo, &n, ins[i].arg, count, next))
            return 0;
    }
    return 1;
}

#if INLINE_NATIVE
#ifdef __aarch64__
static void patch_mov16(unsigned char *out, uint32_t value)
{
    uint32_t word;
    memcpy(&word, out, sizeof(word));
    word |= (value & 0xffff) << 5; /* imm16 in MOVZ/MOVK, initially zero */
    memcpy(out, &word, sizeof(word));
}
#endif

static void patch_index(unsigned char *out, int index)
{
    uint32_t imm = (uint32_t)index * sizeof(Slot);
#ifdef __x86_64__
    memcpy(out + 2, &imm, 4); /* mov imm32,r8d */
#else
    patch_mov16(out, imm);
#endif
}

static void patch_branch(unsigned char *end, unsigned char *target, enum Flow flow)
{
#ifdef __x86_64__
    int32_t rel = (int32_t)(target - end);
    memcpy(end - 4, &rel, 4);
#else
    uint32_t word, rel = (uint32_t)((target - (end - 4)) / 4);
    memcpy(&word, end - 4, 4);
    word |= flow == GO ? rel & 0x3ffffff : (rel & 0x7ffff) << 5;
    memcpy(end - 4, &word, 4);
#endif
}

#endif

#define FRAGMENT_SIZE(n) ((uintptr_t)vm_##n##_end - (uintptr_t)vm_##n##_start)
static size_t site_size(const Op *op)
{
#if INLINE_NATIVE
    return (uintptr_t)op->end - (uintptr_t)op->begin;
#else
    return FRAGMENT_SIZE(site) + (op->flow == RETURN      ? FRAGMENT_SIZE(complete)
                                  : op->operand == BRANCH ? FRAGMENT_SIZE(transfer)
                                                          : FRAGMENT_SIZE(guard));
#endif
}

#if INLINE_NATIVE
typedef struct {
    int step;
    const unsigned char *body;
    size_t size;
} CounterLoop;

/* Match the guard, update, back edge and return of a whole integer counter
 * loop. CPython minor versions differ in where they poll relative to the test. */
static CounterLoop match_counter_loop(const Instruction *ins, int count, PyObject *constants)
{
    CounterLoop none = {0};
    if (count < 7 || count > 12)
        return none;
    int local = ins[0].arg, exit = count - 2;
    if (ins[0].op->begin != vm_load_start ||
        ins[1].op->begin != vm_jfalse_start || ins[1].arg != exit ||
        ins[exit].op->begin != vm_load_start || ins[exit].arg != local ||
        ins[exit + 1].op->begin != vm_ret_start || ins[2].arg != local)
        return none;

    int step, tail;
    if (ins[2].op->begin == vm_inc_local_start || ins[2].op->begin == vm_dec_local_start) {
        step = ins[2].op->begin == vm_inc_local_start ? 1 : -1;
        tail = 3;
    } else {
        if (count < 10 || ins[2].op->begin != vm_load_start ||
            ins[3].op->begin != vm_constant_start ||
            (ins[4].op->begin != vm_add_start && ins[4].op->begin != vm_sub_start) ||
            ins[5].op->begin != vm_store_start || ins[5].arg != local)
            return none;
        PyObject *constant = PyTuple_GET_ITEM(constants, ins[3].arg);
        if (!PyLong_CheckExact(constant))
            return none;
        int overflow;
        long value = PyLong_AsLongAndOverflow(constant, &overflow);
        if (overflow || value < -INT32_MAX || value > INT32_MAX || value == 0)
            return none;
        step = ins[4].op->begin == vm_add_start ? (int)value : -(int)value;
        tail = 6;
    }
    if (exit - tail == 2 && ins[tail].op->begin == vm_poll_start &&
        ins[tail + 1].op->begin == vm_jump_start && ins[tail + 1].arg == 0)
        return (CounterLoop){step, vm_counter_poll_first_start, FRAGMENT_SIZE(counter_poll_first)};
    if (ins[tail].op->begin != vm_load_start || ins[tail].arg != local)
        return none;
    if (exit - tail == 3 && ins[tail + 1].op->begin == vm_poll_start &&
        ins[tail + 2].op->begin == vm_jtrue_start && ins[tail + 2].arg == 2)
        return (CounterLoop){step, vm_counter_poll_first_start, FRAGMENT_SIZE(counter_poll_first)};
    if (exit - tail == 4 && ins[tail + 1].op->begin == vm_jfalse_start &&
        ins[tail + 1].arg == exit && ins[tail + 2].op->begin == vm_poll_start &&
        ins[tail + 3].op->begin == vm_jump_start && ins[tail + 3].arg == 2)
        return (CounterLoop){step, vm_counter_test_first_start, FRAGMENT_SIZE(counter_test_first)};
    return none;
}

static void emit_counter_loop(unsigned char *out, int local, CounterLoop loop)
{
    memcpy(out, vm_counter_slot_start, FRAGMENT_SIZE(counter_slot));
    patch_index(out, local);
    out += FRAGMENT_SIZE(counter_slot);
    memcpy(out, vm_counter_step_start, FRAGMENT_SIZE(counter_step));
#ifdef __aarch64__
    uint32_t step = (uint32_t)loop.step;
    patch_mov16(out, step);
    patch_mov16(out + 4, step >> 16);
#else
    memcpy(out + FRAGMENT_SIZE(counter_step) - 4, &loop.step, 4); /* movq imm32,r11 */
#endif
    out += FRAGMENT_SIZE(counter_step);
    memcpy(out, loop.body, loop.size);
}
#endif

#if INLINE_NATIVE
/* Fold only single-entry instruction sequences, after graph verification.
 * Removed instructions keep their indices until branch offsets are recomputed. */
static size_t fuse_compare_branches(Instruction *ins, int count, int *targets)
{
    memset(targets, 0, count * sizeof(*targets));
    for (int i = 0; i < count; i++)
        if (ins[i].op->operand == BRANCH)
            targets[ins[i].arg] = 1;
    for (int i = 1; i < count; i++) {
        const Op *branch = ins[i].op;
        if (targets[i] || branch->flow != CONDITIONAL)
            continue;
        int when_true = branch->begin == vm_jtrue_start;
        Instruction *prev = &ins[i - 1];
        if (prev->op->begin == vm_load_start) {
            prev->op = &test_local;
            ins[i].op = when_true ? &if_nonzero : &if_zero;
            continue;
        }
        for (size_t k = 0; k < Py_ARRAY_LENGTH(compare_branches); k++) {
            if (prev->op->begin != compare_branches[k].compare)
                continue;
            if (i >= 2 && !targets[i - 1] && ins[i - 2].op &&
                ins[i - 2].op->begin == vm_constant_start) {
                ins[i - 2].op = &compare_constant;
                prev->op = NULL;
            } else if (i >= 3 && !targets[i - 1] && !targets[i - 2] &&
                       ins[i - 2].op && ins[i - 2].op->begin == vm_copy_start && ins[i - 2].arg == 2 &&
                       ins[i - 3].op && ins[i - 3].op->begin == vm_swap_start && ins[i - 3].arg == 2) {
                ins[i - 3].op = &compare_keep_right;
                ins[i - 2].op = prev->op = NULL;
            } else {
                prev->op = &compare_flags;
            }
            ins[i].op = when_true ? &compare_branches[k].if_true : &compare_branches[k].if_false;
            break;
        }
    }
    size_t bytes = FRAGMENT_SIZE(entry);
    for (int i = 0; i < count; i++) {
        ins[i].offset = bytes;
        if (ins[i].op)
            bytes += site_size(ins[i].op);
    }
    return bytes;
}
#endif

static size_t decode_instructions(PyCodeObject *code, PyObject *seq, int count, int nconstants,
                                  Instruction *ins, int *worklist)
{
    size_t bytes = FRAGMENT_SIZE(entry);
    for (int i = 0; i < count; i++) {
        const char *name;
        int arg;
        if (!PyArg_ParseTuple(PyList_GET_ITEM(seq, i), "si", &name, &arg))
            return 0;
        const Op *op = NULL;
        for (size_t j = 0; j < Py_ARRAY_LENGTH(ops); j++)
            if (!strcmp(name, ops[j].name)) {
                op = &ops[j];
                break;
            }
        if (!op || arg < 0 || (op->operand == LOCAL && arg >= code->co_nlocals) ||
            (op->operand == CONST_SLOT && arg >= nconstants) ||
            (op->operand == STACK_SLOT && (arg < 1 || arg > code->co_stacksize)) ||
            (op->operand == BRANCH && arg >= count))
            return 0;
#ifdef __x86_64__
        if (op->begin == vm_bit_count_start && word_popcnt) op = &popcnt_op;
        else if (op->begin == vm_bit_length_start && word_lzcnt) op = &lzcnt_op;
        else if (op->begin == vm_clear_low_start && word_bmi1) op = &blsr_op;
        else if (op->begin == vm_isolate_low_start && word_bmi1) op = &blsi_op;
        else if (op->begin == vm_rshift_start && word_bmi2) op = &sarx_op;
        else if (op->begin == vm_lshift_start && word_bmi2) op = &shlx_op;
#elif defined(__aarch64__)
        if (op->begin == vm_bit_count_start && word_asimd) op = &popcnt_op;
#endif
        ins[i] = (Instruction){op, arg, -1, bytes};
        bytes += site_size(op);
    }
    /* AArch64 conditional branches reach +/- 1 MiB. */
    if (bytes >= 1024 * 1024 || !valid_graph(ins, count, code->co_stacksize, worklist))
        return 0;
    return bytes;
}

#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
/* Only the 3.15 frame evaluator includes CPython's internal long API.
 * Both supported digit widths leave room for a sign in int64_t. */
static inline int64_t two_digit_value(const PyLongObject *n)
{
    const digit *d = n->long_value.ob_digit;
    int64_t magnitude = ((int64_t)d[1] << PyLong_SHIFT) | d[0];
    return _PyLong_IsNegative(n) ? -magnitude : magnitude;
}
#endif

/* Return 1 for a native value, 0 for an unsupported type, -1 on conversion error. */
static int read_slot(int floating, PyObject *o, Slot *slot, int argument)
{
    if (floating) {
        if (!PyFloat_CheckExact(o))
            return 0;
        double v = PyFloat_AS_DOUBLE(o);
        memcpy(&slot->value, &v, sizeof(v));
        slot->owner = (uintptr_t)o;
        return 1;
    }
    if (!PyLong_CheckExact(o) && !PyBool_Check(o))
        return 0;
#if PY_VERSION_HEX >= 0x030C0000
    if (PyUnstable_Long_IsCompact((PyLongObject *)o)) {
        *slot = (Slot){PyUnstable_Long_CompactValue((PyLongObject *)o),
                       PyBool_Check(o) ? 1 : (uintptr_t)o};
        return 1;
    }
#endif
#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
    PyLongObject *num = (PyLongObject *)o;
    Py_ssize_t ndigits = _PyLong_DigitCount(num);
    if (ndigits == 2) {
        *slot = (Slot){two_digit_value(num), (uintptr_t)o};
        return 1;
    }
#if PyLong_SHIFT == 30
    if (argument) {
        /* Only a three-digit value can still fit. Keep the asymmetric
         * INT64_MIN boundary on the checked CPython conversion path. */
        if (ndigits != 3)
            return 0;
        const digit *d = num->long_value.ob_digit;
        if (d[2] < 8) {
            int64_t v = ((int64_t)d[2] << 60) | ((int64_t)d[1] << 30) | d[0];
            *slot = (Slot){_PyLong_IsNegative(num) ? -v : v, (uintptr_t)o};
            return 1;
        }
    }
#endif
#endif
    /* An out-of-range argument is a guard miss. Avoid constructing and
     * clearing an exception on each replay through vectorcall and the frame.
     * Plan constants retain the original conversion error. */
    int overflow = 0;
    long long n = argument ? PyLong_AsLongLongAndOverflow(o, &overflow) : PyLong_AsLongLong(o);
    if (overflow)
        return 0;
    if (n == -1 && PyErr_Occurred())
        return -1;
    *slot = (Slot){n, PyBool_Check(o) ? 1 : (uintptr_t)o};
    return 1;
}

static Program *new_program(PyCodeObject *code, PyObject *constants, int floating, int count)
{
    Py_ssize_t nc = PyTuple_GET_SIZE(constants);
    Program *p = PyMem_Calloc(1, sizeof(*p) + nc * sizeof(Slot));
    if (!p) {
        PyErr_NoMemory();
        return NULL;
    }
#if !INLINE_NATIVE
    p->calls = PyMem_Calloc(count, sizeof(OpCall));
    if (!p->calls) {
        PyErr_NoMemory();
        free_program(p);
        return NULL;
    }
#endif
    p->floating = floating;
    p->owners = Py_NewRef(constants);
    for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(code->co_names); i++) {
        PyObject *name = PyTuple_GET_ITEM(code->co_names, i);
        if (PyUnicode_Check(name) && PyUnicode_CompareWithASCIIString(name, "__in_psyco__") == 0) {
            p->uses_marker = 1;
            break;
        }
    }
    for (Py_ssize_t i = 0; i < nc; i++) {
        if (read_slot(floating, PyTuple_GET_ITEM(constants, i), &p->constants[i], 0) != 1) {
            free_program(p);
            return NULL;
        }
    }
    return p;
}

static void emit_instructions(Program *p, const Instruction *ins, int count)
{
    unsigned char *base = p->page;
    for (int i = 0; i < count; i++) {
        const Op *op = ins[i].op;
        unsigned char *out = base + ins[i].offset;
#if INLINE_NATIVE
        if (!op)
            continue;
        size_t size = site_size(op);
        memcpy(out, op->begin, size);
        if (op->operand == BRANCH)
            patch_branch(out + size, base + ins[ins[i].arg].offset, op->flow);
        else if (op->operand != NONE)
            patch_index(out, ins[i].arg);
#else
        p->calls[i] = (OpCall){op->helper, (unsigned)ins[i].arg,
                               op->operand == BRANCH ? base + ins[ins[i].arg].offset : NULL};
        memcpy(out, vm_site_start, FRAGMENT_SIZE(site));
        patch_site(out, (uint32_t)(i * sizeof(OpCall)));
        out += FRAGMENT_SIZE(site);
        if (op->flow == RETURN)
            memcpy(out, vm_complete_start, FRAGMENT_SIZE(complete));
        else if (op->operand == BRANCH)
            memcpy(out, vm_transfer_start, FRAGMENT_SIZE(transfer));
        else
            memcpy(out, vm_guard_start, FRAGMENT_SIZE(guard));
#endif
    }
}

#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
#include "scalar.h"
#endif

static int emit_program(Program *p, Instruction *ins, int count, size_t bytes, int *worklist)
{
#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
    p->add_scale = !p->floating && count == 6 &&
        ins[0].op->begin == vm_load_start && ins[0].arg == 0 &&
        ins[1].op->begin == vm_load_start && ins[1].arg == 1 &&
        ins[2].op->begin == vm_add_start &&
        ins[3].op->begin == vm_load_start && ins[3].arg == 2 &&
        ins[4].op->begin == vm_mul_start && ins[5].op->begin == vm_ret_start;
    unsigned char scalar[SCALAR_BYTES];
    int pair = 0;
    size_t leaf = scalar_code(scalar, ins, count, p->floating, &pair);
#endif
#if INLINE_NATIVE
    CounterLoop loop = {0};
    if (!p->floating)
        loop = match_counter_loop(ins, count, p->owners);
    if (loop.body)
        bytes = FRAGMENT_SIZE(entry) + FRAGMENT_SIZE(counter_slot) +
                FRAGMENT_SIZE(counter_step) + loop.size;
    else if (!p->floating)
        bytes = fuse_compare_branches(ins, count, worklist);
#endif
#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
    size_t leaf_offset = (bytes + 15) & ~(size_t)15;
    if (leaf)
        bytes = leaf_offset + leaf;
#endif
    unsigned char *base =
        mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (base == MAP_FAILED)
        return 0;
#if INLINE_NATIVE && defined(PSYCO_SCALAR_ENTRY)
    if (leaf) {
        memcpy(base + leaf_offset, scalar, leaf);
        if (pair)
            p->binary_pair = (int (*)(int64_t, int64_t, int64_t *))(base + leaf_offset);
        else
            p->scalar = (int (*)(int64_t, const Slot *, int64_t *))(base + leaf_offset);
    }
#endif
    p->page = base;
    p->bytes = bytes;
    memcpy(base, vm_entry_start, FRAGMENT_SIZE(entry));
#if INLINE_NATIVE
    if (loop.body)
        emit_counter_loop(base + FRAGMENT_SIZE(entry), ins[0].arg, loop);
    else
#endif
        emit_instructions(p, ins, count);
    __builtin___clear_cache((char *)base, (char *)base + bytes);
    return mprotect(base, bytes, PROT_READ | PROT_EXEC) == 0;
}

static Program *assemble_variant(PyCodeObject *code, PyObject *plan, int floating)
{
    if (!PyTuple_Check(plan) || PyTuple_GET_SIZE(plan) != 2)
        return NULL;
    PyObject *seq = PyTuple_GET_ITEM(plan, 0), *constants = PyTuple_GET_ITEM(plan, 1);
    if (!PyList_Check(seq) || !PyTuple_Check(constants))
        return NULL;
    Py_ssize_t count = PyList_GET_SIZE(seq), nc = PyTuple_GET_SIZE(constants);
    if (count < 1 || count > 8192 || nc > 4095)
        return NULL;
    Instruction *ins = PyMem_Calloc(count, sizeof(*ins));
    int *worklist = PyMem_Malloc(count * sizeof(*worklist));
    Program *p = NULL;
    if (!ins || !worklist) {
        PyErr_NoMemory();
        goto done;
    }
    size_t bytes = decode_instructions(code, seq, (int)count, (int)nc, ins, worklist);
    if (!bytes)
        goto done;
    p = new_program(code, constants, floating, (int)count);
    if (p && !emit_program(p, ins, (int)count, bytes, worklist)) {
        free_program(p);
        p = NULL;
    }
done:
    PyMem_Free(worklist);
    PyMem_Free(ins);
    return p;
}

static int run_program(Program *p, Slot *locals, Slot *stack, PollState *poll)
{
#if INLINE_NATIVE
    return ((NativeFn)p->page)(locals, stack, p->constants, poll);
#else
    Machine m = {locals, stack, p->constants, poll};
    return ((NativeFn)p->page)(&m, p->calls);
#endif
}

static int unbox(Program *p, PyObject *o, Slot *slot)
{
    return read_slot(p->floating, o, slot, 1);
}


enum { REDUCE_CRC32 = 5, REDUCE_CRC32C = 6 };

#include "grouped-rows.h"

typedef struct {
    unsigned minimum, maximum, mask;
    int excluded[2], direction;
    int64_t scale;
    const unsigned char *weights;
} ByteFilter;

static unsigned filtered_sum(const unsigned char *data, size_t n, const ByteFilter *f, ByteKernel sum_kernel)
{
    unsigned total = 0;
    if (f->weights) {
        for (size_t i = 0; i < n; i++)
            total += f->weights[data[i]];
        return total;
    }
    if (f->minimum > f->maximum)
        return 0;
    if (f->excluded[0] >= 0) {
        for (size_t i = 0; i < n; i++) {
            unsigned b = data[i];
            if (b >= f->minimum && b <= f->maximum && (int)b != f->excluded[0] && (int)b != f->excluded[1])
                total += b & f->mask;
        }
    } else if (f->maximum == 255 && f->mask == 255) {
        if (!f->minimum)
            return sum_kernel(data, n);
        for (size_t i = 0; i < n; i++)
            total += data[i] >= f->minimum ? data[i] : 0;
    } else {
        for (size_t i = 0; i < n; i++) {
            unsigned b = data[i];
            total += b >= f->minimum && b <= f->maximum ? b & f->mask : 0;
        }
    }
    return total;
}

static int reduce_bytes(Program *p, const unsigned char *data, size_t left, const ByteFilter *filter, PollState *poll,
                        PyObject **result)
{
    if (!left) {
        *result = Py_NewRef(p->owners);
        return 1;
    }
    /* Bound public-ABI work in 64-byte units and poll between chunks on the
     * frame ABI. No Python callback runs during a speculative reduction. */
    if (left / 64 >= poll->remaining)
        return 0;
    int64_t total = p->constants[0].value;
    uint32_t crc = UINT32_MAX;
    int checksum = p->reduction == REDUCE_CRC32 || p->reduction == REDUCE_CRC32C;
    while (left) {
        if (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255)
            return 0;
        size_t n = left > 4096 ? 4096 : left;
        const ByteKernels *kernels = &byte_kernels[byte_tier(n)];
        if (filter) {
            unsigned sum = filtered_sum(data, n, filter, kernels->sum);
            int64_t scaled;
            if (__builtin_mul_overflow(filter->scale, sum, &scaled) ||
                (filter->direction > 0 ? __builtin_add_overflow(total, scaled, &total)
                                       : __builtin_sub_overflow(total, scaled, &total)))
                return 0;
        } else if (checksum) {
            const CrcDispatch *kernel = crc_for(p->reduction == REDUCE_CRC32C, n);
            crc = kernel->update(crc, data, n);
        } else if (p->reduction == 3) {
            total ^= kernels->xor_bytes(data, n);
        } else {
            ByteKernel kernel = kernels->sum;
            if (p->reduction == 2 || p->reduction == -2)
                kernel = kernels->bits;
            else if (p->reduction == 4 || p->reduction == -4)
                kernel = kernels->squares;
            unsigned sum = kernel(data, n);
            /* Every term is nonnegative, so checking each chunk also covers all
             * intermediate Python sums, including subtraction from INT64_MIN. */
            if (p->reduction > 0 ? __builtin_add_overflow(total, sum, &total)
                                 : __builtin_sub_overflow(total, sum, &total))
                return 0;
        }
        data += n;
        left -= n;
    }
    *result = checksum ? PyLong_FromUnsignedLong(~crc) : PyLong_FromLongLong(total);
    return *result ? 1 : -1;
}

static int reduce_view_buffer(Program *p, PyObject *view, const Py_buffer *buf,
                              const ByteFilter *filter, PollState *poll, PyObject **result)
{
    PyObject *base = PyMemoryView_GET_BASE(view);
    int supported = base && PyBytes_CheckExact(base);
#ifndef Py_GIL_DISABLED
    supported = supported || (base && PyByteArray_CheckExact(base));
#endif
    if (supported && buf->ndim == 1 && buf->itemsize == 1 && buf->strides && buf->strides[0] == 1 &&
        !buf->suboffsets && buf->format && (!strcmp(buf->format, "B") || !strcmp(buf->format, "@B")))
        return reduce_bytes(p, buf->buf, (size_t)buf->len, filter, poll, result);
    return 0;
}

static int reduce_view(Program *p, PyObject *view, const ByteFilter *filter, PollState *poll, PyObject **result)
{
#ifdef Py_GIL_DISABLED
    /* A sibling view pins the managed buffer without blocking another
     * thread from releasing the original view. Only bytes-backed data can
     * be read here: a read-only view can still alias mutable storage. */
    PyObject *snapshot = PyMemoryView_FromObject(view);
    if (snapshot) {
        int status = reduce_view_buffer(p, snapshot, PyMemoryView_GET_BUFFER(snapshot), filter, poll, result);
        Py_DECREF(snapshot);
        return status;
    }
#else
    Py_buffer buf;
    if (PyObject_GetBuffer(view, &buf, PyBUF_FULL_RO) == 0) {
        int status = reduce_view_buffer(p, view, &buf, filter, poll, result);
        PyBuffer_Release(&buf);
        return status;
    }
#endif
    /* Replay a released or restricted view at the original bytecode. */
    if (!PyErr_ExceptionMatches(PyExc_BufferError) && !PyErr_ExceptionMatches(PyExc_ValueError))
        return -1;
    PyErr_Clear();
    return 0;
}

static int run_buffer(Program *p, PyObject *values, const ByteFilter *filter,
                      PollState *poll, PyObject **result)
{
    if (PyBytes_CheckExact(values))
        return reduce_bytes(p, (const unsigned char *)PyBytes_AS_STRING(values),
                            (size_t)PyBytes_GET_SIZE(values), filter, poll, result);
    if (PyMemoryView_Check(values))
        return reduce_view(p, values, filter, poll, result);
    return 0;
}

static int filter_bytes(Program *p, PyObject *data, PyObject *minimum, PyObject *scale,
                        PollState *poll, PyObject **result)
{
    if (!PyLong_CheckExact(minimum) || !PyLong_CheckExact(scale))
        return 0;
    int overflow;
    int64_t low = PyLong_AsLongLongAndOverflow(minimum, &overflow);
    if (overflow)
        return 0;
    ByteFilter filter = {.minimum = low <= 0 ? 0 : low > 255 ? 256 : (unsigned)low,
                         .maximum = 255, .mask = 255, .excluded = {-1, -1}, .direction = 1};
    filter.scale = PyLong_AsLongLongAndOverflow(scale, &overflow);
    if (overflow)
        return 0;
    return run_buffer(p, data, &filter, poll, result);
}

static int byte_operand(ByteOperand op, PyObject *const *args, int64_t *out)
{
    if (op.arg < 0) {
        *out = op.literal;
        return 1;
    }
    PyObject *value = args[op.arg];
    if (!PyLong_CheckExact(value))
        return 0;
    int overflow;
    *out = PyLong_AsLongLongAndOverflow(value, &overflow);
    return !overflow;
}

static int scaled_tuple_range(Program *, PyObject *, int64_t, int64_t, PyObject *, PollState *, PyObject **);

/* Compile the predicates into one weight per possible byte. A rejected byte
 * contributes zero. Scale and sign are applied once per reduction chunk. */
static int byte_weights(const ByteLoop *loop, PyObject *const *args, unsigned mask, unsigned char weights[256])
{
    for (unsigned b = 0; b < 256; b++)
        weights[b] = loop->count_matches ? 1 : b & mask;
    for (int i = 0; i < loop->ntests; i++) {
        int64_t bound, test_mask;
        if (!byte_operand(loop->bounds[i], args, &bound) || !byte_operand(loop->test_masks[i], args, &test_mask))
            return 0;
        for (unsigned b = 0; b < 256; b++) {
            int64_t item = b & test_mask;
            int keep;
            switch (loop->comparison[i]) {
            case Py_LT: keep = item < bound; break;
            case Py_LE: keep = item <= bound; break;
            case Py_EQ: keep = item == bound; break;
            case Py_NE: keep = item != bound; break;
            case Py_GT: keep = item > bound; break;
            default:    keep = item >= bound; break;
            }
            if (!keep)
                weights[b] = 0;
        }
    }
    return 1;
}

static int run_byte_loop(Program *p, PyObject *const *args, PollState *poll, PyObject **result)
{
    const ByteLoop *loop = p->byte_loop;
    PyObject *input = args[p->iterable];
    if (loop->tuple_scale && PyTuple_CheckExact(input))
        return scaled_tuple_range(p, input, 0, PyTuple_GET_SIZE(input), args[loop->scale.arg], poll, result);
    ByteFilter f = {.maximum = 255, .excluded = {-1, -1}, .direction = loop->direction};
    int64_t mask;
    if (!byte_operand(loop->mask, args, &mask) || !byte_operand(loop->scale, args, &f.scale))
        return 0;
    f.mask = (unsigned)mask & 255;
    if (loop->masked_tests || loop->count_matches) {
        unsigned char weights[256];
        if (!byte_weights(loop, args, f.mask, weights))
            return 0;
        f.weights = weights;
        return run_buffer(p, input, &f, poll, result);
    }
    for (int i = 0; i < loop->ntests; i++) {
        int64_t value;
        if (!byte_operand(loop->bounds[i], args, &value))
            return 0;
        int cmp = loop->comparison[i];
        /* Clamp outside the byte domain before adjusting an open endpoint. */
        int v = value < 0 ? -1 : value > 255 ? 256 : (int)value;
        if (cmp == Py_NE) {
            if (v >= 0 && v <= 255)
                f.excluded[f.excluded[0] < 0 ? 0 : 1] = v;
        } else {
            int low = cmp == Py_GT ? v + 1 : cmp == Py_GE || cmp == Py_EQ ? v : 0;
            int high = cmp == Py_LT ? v - 1 : cmp == Py_LE || cmp == Py_EQ ? v : 255;
            if (high < 0)
                f.minimum = 256;
            else if ((unsigned)high < f.maximum)
                f.maximum = (unsigned)high;
            if (low > (int)f.minimum)
                f.minimum = (unsigned)low;
        }
    }
    return run_buffer(p, input, &f, poll, result);
}

/* Sum an already checked span. The optional SIMD prefix verifies the entire
 * batch belongs to CPython's small-int cache before using its pointer offsets. */
static inline int sum_tuple_span(Program *p, PyObject *const *items, Py_ssize_t count, int direction,
                                 PollState *poll, int64_t *accumulator)
{
    int64_t total = *accumulator;
    Py_ssize_t i = 0;
#ifdef PSYCO_CACHED_TUPLE
    if (count >= 32 && cached_tuple_kernel) {
        /* Bound every prefix, since a chunk may contain both signs. */
        int64_t margin = (int64_t)count * (_PY_NSMALLPOSINTS + _PY_NSMALLNEGINTS);
        if (total >= INT64_MIN + margin && total <= INT64_MAX - margin) {
            uintptr_t zero = (uintptr_t)Py_GetConstantBorrowed(Py_CONSTANT_ZERO);
            uintptr_t base = zero - _PY_NSMALLNEGINTS * sizeof(PyLongObject);
            while (count - i >= 8) {
                if (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255)
                    return 0;
                size_t n = count - i > 512 ? 512 : (size_t)(count - i) & ~(size_t)7;
                int64_t sum;
                if (!cached_tuple_kernel(items + i, n, base, &sum))
                    break;
                total += direction > 0 ? sum : -sum;
                i += (Py_ssize_t)n;
            }
        }
    }
#endif
    for (; i < count; i++) {
        if ((i & 63) == 0 && (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255))
            return 0;
        PyObject *item = items[i];
        if (!PyLong_CheckExact(item))
            return 0;
        Slot value;
        int ok = unbox(p, item, &value);
        if (ok != 1)
            return ok;
        if (direction > 0 ? __builtin_add_overflow(total, value.value, &total)
                             : __builtin_sub_overflow(total, value.value, &total))
            return 0;
    }
    *accumulator = total;
    return 1;
}

/* Keep the rounded product and running total in Python's evaluation order. */
static int sum_float_span(PyObject *const *items, Py_ssize_t count, double scale,
                          PollState *poll, double *accumulator)
{
    double total = *accumulator;
    for (Py_ssize_t j = 0; j < count; j++) {
        if ((j & 63) == 0 && (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255))
            return 0;
        PyObject *item = items[j];
        double x;
        if (PyFloat_CheckExact(item))
            x = PyFloat_AS_DOUBLE(item);
        else if (PyLong_CheckExact(item)) {
            x = PyLong_AsDouble(item);
            if (x == -1.0 && PyErr_Occurred()) {
                if (!PyErr_ExceptionMatches(PyExc_OverflowError))
                    return -1;
                PyErr_Clear();
                return 0;
            }
        } else
            return 0;
        volatile double product = x * scale;
        /* Force binary64 addition on machines with excess register precision. */
        volatile double rounded = total + product;
        total = rounded;
    }
    *accumulator = total;
    return 1;
}

/* The caller has established that values is an exact tuple. */
static int scaled_tuple_range(Program *p, PyObject *values, int64_t i, int64_t stop, PyObject *multiplier,
                              PollState *poll, PyObject **result)
{
    int ok;
    if (i >= stop) {
        *result = Py_NewRef(p->owners);
        return 1;
    }
    Py_ssize_t length = PyTuple_GET_SIZE(values);
    if (i < -length || stop > length || (uint64_t)stop - (uint64_t)i >= poll->remaining)
        return 0;
    int floating = PyFloat_CheckExact(multiplier);
    double scale = 0.0, float_total = 0.0;
    int64_t int_total = 0;
    Slot factor = {0};
    if (floating)
        scale = PyFloat_AS_DOUBLE(multiplier);
    else {
        if (!PyLong_CheckExact(multiplier))
            return 0;
        ok = unbox(p, multiplier, &factor);
        if (ok != 1)
            return ok;
    }
    /* Normalize negative indices in their own span. A miss can replay the
     * prefix because only exact builtins have been read. */
    PyObject *const *items = ((PyTupleObject *)values)->ob_item;
    while (i < stop) {
        int64_t end = i < 0 && stop > 0 ? 0 : stop;
        PyObject *const *first = items + (i < 0 ? length + i : i);
        Py_ssize_t count = (Py_ssize_t)(end - i);
        ok = floating ? sum_float_span(first, count, scale, poll, &float_total)
                      : sum_tuple_span(p, first, count, 1, poll, &int_total);
        if (ok != 1)
            return ok;
        i = end;
    }
    if (floating) {
        /* Replay NaNs to preserve CPython's observable sign and payload. */
        if (Py_IS_NAN(float_total))
            return 0;
        *result = PyFloat_FromDouble(float_total);
    } else {
        /* Exact integer multiplication distributes over the sum. */
        if (__builtin_mul_overflow(int_total, factor.value, &int_total))
            return 0;
        *result = PyLong_FromLongLong(int_total);
    }
    return *result ? 1 : -1;
}

static int scaled_tuple(Program *p, PyObject *const *args, PollState *poll, PyObject **result)
{
    if (!PyTuple_CheckExact(args[0]) || !PyLong_CheckExact(args[1]) || !PyLong_CheckExact(args[2]))
        return 0;
    Slot start, limit;
    int ok = unbox(p, args[1], &start);
    if (ok != 1)
        return ok;
    ok = unbox(p, args[2], &limit);
    if (ok != 1)
        return ok;
    return scaled_tuple_range(p, args[0], start.value, limit.value, args[3], poll, result);
}

/* A failed guard must precede any Python-visible iterator or method call. */
static int run_reduction(Program *p, PyObject *values, PollState *poll, PyObject **result)
{
    if (PyBytes_CheckExact(values) || PyMemoryView_Check(values))
        return run_buffer(p, values, NULL, poll, result);
    if (!PyTuple_CheckExact(values) || (p->reduction != 1 && p->reduction != -1))
        return 0;
    Py_ssize_t count = PyTuple_GET_SIZE(values);
    if (count == 0) {
        *result = Py_NewRef(p->owners);
        return 1;
    }
    if ((size_t)count >= poll->remaining)
        return 0;
    int64_t total = p->constants[0].value;
    int ok = sum_tuple_span(p, ((PyTupleObject *)values)->ob_item, count, p->reduction, poll, &total);
    if (ok != 1)
        return ok;
    *result = PyLong_FromLongLong(total);
    return *result ? 1 : -1;
}

static int parse_byte_operand(PyObject *obj, int nargs, ByteOperand *out)
{
    long long value;
    if (!PyArg_ParseTuple(obj, "iL", &out->arg, &value))
        return 0;
    out->literal = value;
    return out->arg >= -1 && out->arg < nargs;
}

static Program *assemble_byte_loop(PyCodeObject *code, PyObject *plan)
{
    const char *kind;
    PyObject *tests, *mask, *scale;
    int iterable, nargs = code->co_argcount + code->co_kwonlyargcount;
    ByteLoop spec = {0};
    if (!PyArg_ParseTuple(plan, "siO!OOi", &kind, &iterable, &PyTuple_Type, &tests, &mask, &scale,
                          &spec.direction) || (strcmp(kind, "byte_loop") && strcmp(kind, "byte_count")) || nargs > MAX_BYTE_ARGS ||
        iterable < 0 || iterable >= nargs || PyTuple_GET_SIZE(tests) > 2 ||
        (spec.direction != 1 && spec.direction != -1) ||
        (mask != Py_None && !parse_byte_operand(mask, nargs, &spec.mask)) ||
        !parse_byte_operand(scale, nargs, &spec.scale))
        return NULL;
    spec.count_matches = strcmp(kind, "byte_count") == 0;
    spec.ntests = (int)PyTuple_GET_SIZE(tests);
    if (mask == Py_None) {
        spec.mask = (ByteOperand){-1, 255};
        spec.tuple_scale = !spec.count_matches && !spec.ntests && spec.direction == 1 && spec.scale.arg >= 0;
    }
    for (int i = 0; i < spec.ntests; i++) {
        PyObject *bound, *test_mask = NULL;
        spec.test_masks[i] = (ByteOperand){-1, 255};
        if (!PyArg_ParseTuple(PyTuple_GET_ITEM(tests, i), "iO|O", &spec.comparison[i], &bound, &test_mask) ||
            (test_mask && !parse_byte_operand(test_mask, nargs, &spec.test_masks[i])) ||
            spec.comparison[i] < Py_LT || spec.comparison[i] > Py_GE ||
            !parse_byte_operand(bound, nargs, &spec.bounds[i]))
            return NULL;
        if (test_mask)
            spec.masked_tests = 1;
    }
    Program *p = PyMem_Calloc(1, sizeof(*p) + sizeof(Slot));
    if (!p) {
        PyErr_NoMemory();
        return NULL;
    }
    p->byte_loop = PyMem_Malloc(sizeof(spec));
    if (!p->byte_loop) {
        free_program(p);
        PyErr_NoMemory();
        return NULL;
    }
    *p->byte_loop = spec;
    p->batch = BYTE_LOOP;
    p->iterable = iterable;
    p->owners = PyLong_FromLong(0);
    if (!p->owners) {
        free_program(p);
        return NULL;
    }
    return p;
}

static Program *assemble(PyCodeObject *code, PyObject *plans)
{
    if (PyTuple_CheckExact(plans) && PyTuple_GET_SIZE(plans) == 6)
        return assemble_byte_loop(code, plans);
    if (PyUnicode_CheckExact(plans)) {
        int grouped = PyUnicode_CompareWithASCIIString(plans, "grouped_rows") == 0;
#ifdef Py_GIL_DISABLED
        /* A concurrent writer can replace a row or the global int binding. */
        if (grouped)
            return NULL;
#endif
        int scaled = PyUnicode_CompareWithASCIIString(plans, "scaled_tuple") == 0;
        if ((!grouped && !scaled && PyUnicode_CompareWithASCIIString(plans, "filtered_bytes") != 0) ||
            code->co_argcount != (grouped ? 2 : scaled ? 4 : 3) || code->co_kwonlyargcount)
            return NULL;
        Program *p = PyMem_Calloc(1, sizeof(*p) + sizeof(Slot));
        if (!p) {
            PyErr_NoMemory();
            return NULL;
        }
        p->batch = grouped ? GROUPED_ROWS : scaled ? SCALED_TUPLE : FILTERED_BYTES;
        p->owners = PyLong_FromLong(0);
        if (!p->owners) {
            free_program(p);
            return NULL;
        }
        return p;
    }
    if (PyTuple_Check(plans) && PyTuple_GET_SIZE(plans) == 4) {
        const char *kind;
        PyObject *initial;
        int iterable, reduction;
        if (!PyArg_ParseTuple(plans, "siO!i", &kind, &iterable, &PyLong_Type, &initial, &reduction))
            return NULL;
        if ((strcmp(kind, "reduction") && strcmp(kind, "tuple_reduction")) || !PyLong_CheckExact(initial) ||
            iterable < 0 || iterable >= code->co_argcount + code->co_kwonlyargcount ||
            (reduction == 0 || reduction == -3 || reduction < -4 || reduction > REDUCE_CRC32C))
            return NULL;
        Slot start;
        if (read_slot(0, initial, &start, 0) != 1)
            return NULL;
        Program *p = PyMem_Calloc(1, sizeof(*p) + sizeof(Slot));
        if (!p) {
            PyErr_NoMemory();
            return NULL;
        }
        p->reduction = reduction;
        p->iterable = iterable;
        p->owners = Py_NewRef(initial);
        p->constants[0] = start;
        return p;
    }
    if (!PyTuple_Check(plans) || PyTuple_GET_SIZE(plans) != 2)
        return NULL;
    Program *ints = assemble_variant(code, PyTuple_GET_ITEM(plans, 0), 0);
    if (PyErr_Occurred())
        return NULL;
    Program *floats = assemble_variant(code, PyTuple_GET_ITEM(plans, 1), 1);
    if (PyErr_Occurred()) {
        free_program(ints);
        return NULL;
    }
    if (!ints)
        return floats;
    ints->alternative = floats;
    return ints;
}

static Program *variant_for(Program *p, PyObject *first)
{
    if (p->alternative && first && PyFloat_CheckExact(first))
        return p->alternative;
    return p;
}

static PyObject *box(Program *p, Slot value)
{
    if (value.owner == 1)
        return PyBool_FromLong(value.value);
    if (value.owner)
        return Py_NewRef((PyObject *)value.owner);
    if (p->floating) {
        double v;
        memcpy(&v, &value.value, sizeof(v));
        return PyFloat_FromDouble(v);
    }
    return PyLong_FromLongLong(value.value);
}
