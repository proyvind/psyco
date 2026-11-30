/* A reader has the field offsets of one validated type layout and
 * returns a borrowed object or NULL to replay in Python. Each fragment
 * either returns or falls through to the next field of the expression. */
#include "../ivm/asm-fragment.h"
#if defined(__x86_64__)
VM_ASM_FRAGMENT(field_load, "mov 0x12345678(%rdi),%rax");
VM_ASM_FRAGMENT(field_negate, "cmp %rdx,%rax\nje 1f\ncmp %rcx,%rax\njne 2f\n"
                              "mov %rdx,%rax\njmp 3f\n1: mov %rcx,%rax\njmp 3f\n2: xor %eax,%eax\nret\n3:");
#define FIELD_STOP(name, stop, next) VM_ASM_FRAGMENT(name, "cmp " next ",%rax\nje 2f\n" \
    "cmp " stop ",%rax\nje 1f\nxor %eax,%eax\n1: ret\n2:")
FIELD_STOP(field_true, "%rdx", "%rcx");
FIELD_STOP(field_false, "%rcx", "%rdx");
VM_ASM_FRAGMENT(field_return, "ret");
#elif defined(__aarch64__)
VM_ASM_FRAGMENT(field_load, "ldr x9,[x0,#0]");
VM_ASM_FRAGMENT(field_negate, "cmp x9,x2\nb.eq 1f\ncmp x9,x3\nb.ne 2f\n"
                              "mov x9,x2\nb 3f\n1: mov x9,x3\nb 3f\n2: mov x0,xzr\nret\n3:");
#define FIELD_STOP(name, stop, next) VM_ASM_FRAGMENT(name, "cmp x9," next "\nb.eq 2f\n" \
    "cmp x9," stop "\ncsel x0,x9,xzr,eq\nret\n2:")
FIELD_STOP(field_true, "x2", "x3");
FIELD_STOP(field_false, "x3", "x2");
VM_ASM_FRAGMENT(field_return, "mov x0,x9\nret");
#endif
#undef FIELD_STOP
#undef VM_ASM_FRAGMENT

typedef struct {
    const unsigned char *begin, *end;
} FieldFragment;
#define FIELD_FRAGMENT(name) (FieldFragment){vm_##name##_start, vm_##name##_end}

static void emit_field_reader(FieldPlan *p, FieldLayout *layout)
{
    FieldFragment parts[1 + 3 * MAX_FIELDS];
    int n = 0;
    parts[n++] = FIELD_FRAGMENT(entry);
    for (int i = 0; i < p->count; i++) {
        unsigned char flags = p->action.flags[i];
        parts[n++] = FIELD_FRAGMENT(field_load);
        if (flags & FIELD_NEGATE)
            parts[n++] = FIELD_FRAGMENT(field_negate);
        if (flags & FIELD_RETURN_TRUE)
            parts[n++] = FIELD_FRAGMENT(field_true);
        else if (flags & FIELD_RETURN_FALSE)
            parts[n++] = FIELD_FRAGMENT(field_false);
        else
            parts[n++] = FIELD_FRAGMENT(field_return);
    }
    size_t bytes = 0;
    for (int i = 0; i < n; i++)
        bytes += (uintptr_t)parts[i].end - (uintptr_t)parts[i].begin;
    unsigned char *page = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED)
        return;
    unsigned char *out = page;
    unsigned field = 0;
    for (int i = 0; i < n; i++) {
        size_t size = (uintptr_t)parts[i].end - (uintptr_t)parts[i].begin;
        memcpy(out, parts[i].begin, size);
        if (parts[i].begin == vm_field_load_start) {
            uint32_t index = layout->indices[field++];
#ifdef __x86_64__
            uint32_t displacement = index * sizeof(PyObject *);
            memcpy(out + size - sizeof(displacement), &displacement, sizeof(displacement));
#else
            uint32_t word;
            memcpy(&word, out, sizeof(word));
            word |= index << 10;
            memcpy(out, &word, sizeof(word));
#endif
        }
        out += size;
    }
    __builtin___clear_cache((char *)page, (char *)out);
    if (mprotect(page, bytes, PROT_READ | PROT_EXEC) != 0) {
        munmap(page, bytes);
        return;
    }
    layout->reader = (FieldReader)page;
    layout->bytes = bytes;
}
#undef FIELD_FRAGMENT
