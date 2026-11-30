/* Baseline native lowering for the specializing compiler's stack IR.
 * The mutable IR (including branch destinations) is data. Native blocks
 * contain only immutable code and addresses of known operation helpers. */
#include <errno.h>
#include <stdint.h>
#include <sys/mman.h>
#include <unistd.h>

typedef struct {
    word_t accumulator;
    word_t *stack;
    code_t *ip;
    word_t condition;
    vmstackframe_t *current;
    PyVMStack *owner;
} vm_native_state;

typedef void (*vm_native_fn)(vm_native_state *);
typedef struct {
    vm_native_fn execute;
    unsigned char size;
    unsigned char ends_block;
    const unsigned char *start, *end;
} vm_operation;

/* Use the same generated operation semantics as the interpreter, including
 * stack relocation, recursive calls and lazy specialization callbacks. */
#undef impl_ret
#define impl_ret(addr) if ((addr) == 0) { state->ip = NULL; return; } \
                       else nextip = (code_t *)(addr)
#define VM_OP_BEGIN(N) static void vm_op_##N(vm_native_state *state) { \
    word_t accum = state->accumulator, flag = state->condition, tmp __attribute__((unused)); \
    word_t *sp = state->stack; code_t *nextip = state->ip + 1; \
    vmstackframe_t *frame = state->current; PyVMStack *vmst __attribute__((unused)) = state->owner;
#define VM_OP_END state->accumulator = accum; state->condition = flag; \
    state->stack = sp; state->ip = nextip; state->current = frame; }

#include "native64-asm.h"
#include "prolog/native-ops.i"

#undef VM_OP_BEGIN
#undef VM_OP_END

/* Verify the field offsets used by both assemblers. */
typedef char vm_check_layout[(offsetof(vm_native_state, stack) == 8 &&
                              offsetof(vm_native_state, ip) == 16 &&
                              offsetof(vm_native_state, condition) == 24) ? 1 : -1];

#define VM_BLOCK_OPS 32
#define VM_CACHE_SETS 512
#define VM_CACHE_WAYS 4
typedef struct {
    code_t *entry;
    void *machine_code;
    unsigned char count;
    unsigned char ops[VM_BLOCK_OPS];
    unsigned active;
    unsigned long layout_generation;
} vm_native_block;

typedef struct {
    vm_native_block ways[VM_CACHE_WAYS];
    unsigned next;
} vm_cache_set;

static vm_cache_set vm_blocks[VM_CACHE_SETS];
static unsigned long vm_native_compiled, vm_native_entered;

static int vm_block_matches(vm_native_block *block, const code_t *ip)
{
    unsigned i;
    if (block->entry != ip)
        return 0;
    if (block->layout_generation == vm_layout_generation)
        return 1;
    for (i = 0; i < block->count; i++) {
        if (*ip != block->ops[i])
            return 0;
        ip += vm_ops[*ip].size;
    }
    block->layout_generation = vm_layout_generation;
    return 1;
}

static int vm_emit_fragment(unsigned char **out, const unsigned char *limit,
                            const unsigned char *start, const unsigned char *end)
{
    size_t bytes = (uintptr_t)end - (uintptr_t)start;
    if (bytes > (size_t)(limit - *out))
        return 0;
    memcpy(*out, start, bytes);
    *out += bytes;
    return 1;
}

#define VM_COPY(name) do { \
    if (!vm_emit_fragment(&out, limit, vm_##name##_start, vm_##name##_end)) \
        goto fallback; \
} while (0)

static int vm_compile_block(vm_native_block *block, code_t *entry)
{
    static size_t pagesize;
    static int executable_denied;
    code_t *ip = entry;
    unsigned char *out, *base, *limit;
    unsigned i;
    int registers_live = 0;
    if (executable_denied)
        return 0;
    if (!pagesize) {
        long size = sysconf(_SC_PAGESIZE);
        if (size < 4096)
            return 0;
        pagesize = (size_t)size;
    }
    if (block->machine_code) {
        munmap(block->machine_code, pagesize);
        block->entry = NULL;
        block->machine_code = NULL;
    }
    base = mmap(NULL, pagesize, PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (base == MAP_FAILED)
        return 0;
    out = base;
    limit = base + pagesize;
    VM_COPY(enter);
    for (i = 0; i < VM_BLOCK_OPS; ) {
        unsigned op = *ip;
        const vm_operation *info;
        if (!op || op >= sizeof(vm_ops)/sizeof(vm_ops[0]))
            psyco_fatal_msg("invalid native IR opcode");
        info = &vm_ops[op];
        block->ops[i++] = op;
        if (info->start != NULL && !PSYCO_DEBUG) {
            if (!registers_live) {
                VM_COPY(fill);
                registers_live = 1;
            }
            if (!vm_emit_fragment(&out, limit, info->start, info->end))
                goto fallback;
        } else {
            unsigned char *literal;
            if (registers_live) {
                VM_COPY(spill);
                registers_live = 0;
            }
            literal = out;
            VM_COPY(call);
            literal += (uintptr_t)vm_callee - (uintptr_t)vm_call_start;
            memcpy(literal, &info->execute, sizeof(info->execute));
        }
        ip += info->size;
        if (info->ends_block)
            break;
    }
    if (registers_live) {
        VM_COPY(spill);
    }
    VM_COPY(leave);
    __builtin___clear_cache((char *)base, (char *)out);
    if (mprotect(base, pagesize, PROT_READ | PROT_EXEC) != 0) {
        executable_denied = errno == EACCES || errno == EPERM;
        goto fallback;
    }
    block->entry = entry;
    block->machine_code = base;
    block->count = i;
    block->layout_generation = vm_layout_generation;
    vm_native_compiled++;
    return 1;

fallback:
    munmap(base, pagesize);
    return 0;
}

static word_t vm_interpreter_main_loop(PyVMStack *vmst, code_t *entry)
{
    vm_native_state state;
    state.accumulator = 0;
    state.stack = (word_t *)vmst->topframe->sp;
    state.ip = entry;
    state.condition = 0;
    state.current = vmst->topframe;
    state.owner = vmst;
    while (state.ip) {
        uintptr_t key = (uintptr_t)state.ip;
        vm_cache_set *set = &vm_blocks[(key ^ (key >> 11)) % VM_CACHE_SETS];
        vm_native_block *block = NULL;
        unsigned i;
        for (i = 0; i < VM_CACHE_WAYS; i++) {
            if (vm_block_matches(&set->ways[i], state.ip)) {
                block = &set->ways[i];
                break;
            }
        }
        if (!block) {
            vm_native_block *candidate = &set->ways[set->next++ % VM_CACHE_WAYS];
            if (!candidate->active && vm_compile_block(candidate, state.ip))
                block = candidate;
        }
        if (block) {
            /* CPython may release the GIL or re-enter compiled Python in a
             * C callback. The current executable page must stay mapped. */
            block->active++;
            vm_native_entered++;
            ((vm_native_fn)block->machine_code)(&state);
            block->active--;
        } else {
            unsigned op = *state.ip;
            if (!op || op >= sizeof(vm_ops)/sizeof(vm_ops[0]))
                psyco_fatal_msg("invalid native IR opcode");
            vm_ops[op].execute(&state);
        }
    }
    return state.condition;
}

DEFINEFN PyObject *psyco_native_stats(PyObject *self, PyObject *unused)
{
    return Py_BuildValue("(kk)", vm_native_compiled, vm_native_entered);
}
