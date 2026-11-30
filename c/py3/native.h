#include <stdint.h>
#include "cpu.h"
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
typedef struct Program {
    struct Program *alternative;
    int floating;
#if !INLINE_NATIVE
    OpCall *calls;
#endif
    void *page;
    size_t bytes;
    int uses_marker;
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
#define B(n) OP(n, NONE, 2, -1, NEXT)
#define U(n) OP(n, NONE, 1, 0, NEXT)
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
static void patch_index(unsigned char *out, int index)
{
    uint32_t imm = (uint32_t)index * sizeof(Slot);
#ifdef __x86_64__
    memcpy(out + 2, &imm, 4); /* mov imm32,r8d */
#else
    uint32_t word;
    memcpy(&word, out, 4);
    word |= imm << 5; /* movz w8,imm16 */
    memcpy(out, &word, 4);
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

#ifdef __x86_64__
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
    out += FRAGMENT_SIZE(counter_step);
    memcpy(out - 4, &loop.step, 4); /* sign-extended imm32 in movq imm32,r11 */
    memcpy(out, loop.body, loop.size);
}
#endif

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
    int *todo = PyMem_Malloc(count * sizeof(*todo));
    Program *p = NULL;
    if (!ins || !todo) {
        PyErr_NoMemory();
        goto done;
    }
    size_t bytes = (uintptr_t)vm_entry_end - (uintptr_t)vm_entry_start;
    for (int i = 0; i < count; i++) {
        const char *name;
        int arg;
        if (!PyArg_ParseTuple(PyList_GET_ITEM(seq, i), "si", &name, &arg))
            goto done;
        const Op *op = NULL;
        for (size_t j = 0; j < sizeof(ops) / sizeof(ops[0]); j++)
            if (!strcmp(name, ops[j].name)) {
                op = &ops[j];
                break;
            }
        if (!op || arg < 0 || (op->operand == LOCAL && arg >= code->co_nlocals) ||
            (op->operand == CONST_SLOT && arg >= nc) ||
            (op->operand == STACK_SLOT && (arg < 1 || arg > code->co_stacksize)) ||
            (op->operand == BRANCH && arg >= count))
            goto done;
        ins[i] = (Instruction){op, arg, -1, bytes};
        bytes += site_size(op);
    }
    /* AArch64 conditional branches reach +/- 1 MiB. */
    if (bytes >= 1024 * 1024 || !valid_graph(ins, count, code->co_stacksize, todo))
        goto done;
#ifdef __x86_64__
    CounterLoop loop = {0};
    if (!floating)
        loop = match_counter_loop(ins, (int)count, constants);
    if (loop.body)
        bytes = FRAGMENT_SIZE(entry) + FRAGMENT_SIZE(counter_slot) +
                FRAGMENT_SIZE(counter_step) + loop.size;
#endif
    p = PyMem_Calloc(1, sizeof(*p) + nc * sizeof(Slot));
    if (!p) {
        PyErr_NoMemory();
        goto done;
    }
#if !INLINE_NATIVE
    p->calls = PyMem_Calloc(count, sizeof(OpCall));
    if (!p->calls) {
        PyErr_NoMemory();
        goto fail;
    }
#endif
    p->floating = floating;
    p->owners = Py_NewRef(constants);
    for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(code->co_names); i++) {
        PyObject *name = PyTuple_GET_ITEM(code->co_names, i);
        if (PyUnicode_Check(name) && PyUnicode_CompareWithASCIIString(name, "__in_psyco__") == 0)
            p->uses_marker = 1;
    }
    for (int i = 0; i < nc; i++) {
        PyObject *o = PyTuple_GET_ITEM(constants, i);
        if (floating) {
            if (!PyFloat_CheckExact(o))
                goto fail;
            double number = PyFloat_AS_DOUBLE(o);
            memcpy(&p->constants[i].value, &number, sizeof(number));
            p->constants[i].owner = (uintptr_t)o;
            continue;
        }
        if (!PyLong_CheckExact(o) && !PyBool_Check(o))
            goto fail;
        p->constants[i] = (Slot){PyLong_AsLongLong(o), PyBool_Check(o) ? 1 : (uintptr_t)o};
        if (PyErr_Occurred())
            goto fail;
    }
    unsigned char *base =
        mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (base == MAP_FAILED)
        goto fail;
    p->page = base;
    p->bytes = bytes;
    memcpy(base, vm_entry_start, FRAGMENT_SIZE(entry));
#ifdef __x86_64__
    if (loop.body) {
        emit_counter_loop(base + FRAGMENT_SIZE(entry), ins[0].arg, loop);
        goto seal;
    }
#endif
    for (int i = 0; i < count; i++) {
        const Op *op = ins[i].op;
        unsigned char *out = base + ins[i].offset;
#if INLINE_NATIVE
        size_t size = (uintptr_t)op->end - (uintptr_t)op->begin;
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
#ifdef __x86_64__
seal:
#endif
    __builtin___clear_cache((char *)base, (char *)base + bytes);
    if (mprotect(base, bytes, PROT_READ | PROT_EXEC))
        goto fail;
    goto done;
fail:
    free_program(p);
    p = NULL;
done:
    PyMem_Free(ins);
    PyMem_Free(todo);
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

static Program *assemble(PyCodeObject *code, PyObject *plans)
{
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

static int unbox(Program *p, PyObject *o, Slot *slot)
{
    if (p->floating) {
        if (!PyFloat_CheckExact(o))
            return 0;
        double v = PyFloat_AS_DOUBLE(o);
        memcpy(&slot->value, &v, sizeof(v));
        slot->owner = (uintptr_t)o;
        return 1;
    }
    if (!PyLong_CheckExact(o) && !PyBool_Check(o))
        return 0;
    long long n = PyLong_AsLongLong(o);
    if (n == -1 && PyErr_Occurred()) {
        if (!PyErr_ExceptionMatches(PyExc_OverflowError))
            return -1;
        PyErr_Clear();
        return 0;
    }
    *slot = (Slot){n, PyBool_Check(o) ? 1 : (uintptr_t)o};
    return 1;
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
