#include "portable-asm.h"

typedef struct {
    Slot *locals, *top;
    const Slot *constants;
    PollState *poll;
} Machine;
typedef struct OpCall OpCall;
typedef uintptr_t (*Helper)(Machine *, const OpCall *);
struct OpCall {
    Helper run;
    unsigned arg;
    const void *target;
};
#define HELPER(n) static uintptr_t h_##n(Machine *m, const OpCall *c)
HELPER(load)
{
    Slot v = m->locals[c->arg];
    if (v.owner == UINTPTR_MAX)
        return 0;
    *m->top++ = v;
    return 1;
}
HELPER(constant)
{
    *m->top++ = m->constants[c->arg];
    return 1;
}
HELPER(store)
{
    m->locals[c->arg] = *--m->top;
    return 1;
}
static inline uintptr_t update_local(Slot *slot, int delta)
{
    if (slot->owner == UINTPTR_MAX || __builtin_add_overflow(slot->value, delta, &slot->value))
        return 0;
    slot->owner = 0;
    return 1;
}
HELPER(inc_local) { return update_local(&m->locals[c->arg], 1); }
HELPER(dec_local) { return update_local(&m->locals[c->arg], -1); }
HELPER(copy)
{
    Slot v = m->top[-(int)c->arg];
    *m->top++ = v;
    return 1;
}
HELPER(swap)
{
    Slot *a = m->top - 1, *b = m->top - c->arg;
    Slot tmp = *a;
    *a = *b;
    *b = tmp;
    return 1;
}
HELPER(drop)
{
    --m->top;
    return 1;
}
#define CHECKED(n)                                                                                 \
    HELPER(n)                                                                                      \
    {                                                                                              \
        Slot b = *--m->top, *a = m->top - 1;                                                       \
        if (__builtin_##n##_overflow(a->value, b.value, &a->value))                                \
            return 0;                                                                              \
        a->owner = 0;                                                                              \
        return 1;                                                                                  \
    }
CHECKED(add)
CHECKED(sub) CHECKED(mul)
HELPER(square)
{
    Slot *a = m->top - 1;
    int64_t value;
    if (__builtin_mul_overflow(a->value, a->value, &value))
        return 0;
    *a = (Slot){value, 0};
    return 1;
}
#define BITS(n, op)                                                                                \
    HELPER(n)                                                                                      \
    {                                                                                              \
        Slot b = *--m->top, *a = m->top - 1;                                                       \
        a->value = a->value op b.value;                                                            \
        a->owner = (a->owner == 1 && b.owner == 1);                                                \
        return 1;                                                                                  \
    }
    BITS(bitand, &) BITS(bitor, |) BITS(bitxor, ^)
#define CMP(n, op)                                                                                 \
    HELPER(n)                                                                                      \
    {                                                                                              \
        Slot b = *--m->top, *a = m->top - 1;                                                       \
        a->value = a->value op b.value;                                                            \
        a->owner = 1;                                                                              \
        return 1;                                                                                  \
    }
        CMP(eq, ==) CMP(ne, !=) CMP(lt, <) CMP(le, <=) CMP(gt, >) CMP(ge, >=)
static inline int exact_double_slot(Slot *slot)
{
    if (slot->value < -(INT64_C(1) << 53) || slot->value >= (INT64_C(1) << 53))
        return 0;
    double value = (double)slot->value;
    memcpy(&slot->value, &value, sizeof(value));
    return 1;
}
HELPER(float_top) { return exact_double_slot(m->top - 1); }
HELPER(float_left) { return exact_double_slot(m->top - 2); }

#define FLOAT_OP(n, op)                                                                            \
    HELPER(n)                                                                                      \
    {                                                                                              \
        Slot b = *--m->top, *a = m->top - 1;                                                       \
        double x, y;                                                                               \
        memcpy(&x, &a->value, 8);                                                                  \
        memcpy(&y, &b.value, 8);                                                                   \
        x = x op y;                                                                                \
        memcpy(&a->value, &x, 8);                                                                  \
        a->owner = 0;                                                                              \
        return 1;                                                                                  \
    }
            FLOAT_OP(fadd, +) FLOAT_OP(fsub, -) FLOAT_OP(fmul, *) HELPER(fdiv)
{
    Slot b = *--m->top, *a = m->top - 1;
    double x, y;
    memcpy(&x, &a->value, 8);
    memcpy(&y, &b.value, 8);
    if (y == 0.0)
        return 0;
    x /= y;
    memcpy(&a->value, &x, 8);
    a->owner = 0;
    return 1;
}
HELPER(fneg)
{
    Slot *a = m->top - 1;
    double v;
    memcpy(&v, &a->value, 8);
    v = -v;
    memcpy(&a->value, &v, 8);
    a->owner = 0;
    return 1;
}
static uint64_t word_magnitude(int64_t n)
{
    return n < 0 ? 0 - (uint64_t)n : (uint64_t)n;
}
#if defined(__i386__)
static __attribute__((target("popcnt"), noinline)) unsigned popcnt_word(uint64_t n)
{
    return __builtin_popcountll(n);
}
static __attribute__((target("lzcnt"), noinline)) unsigned length_word(uint64_t n)
{
    return n ? 64 - __builtin_clzll(n) : 0;
}
#endif
HELPER(bit_count)
{
    Slot *a = m->top - 1;
    uint64_t n = word_magnitude(a->value);
#ifdef __i386__
    a->value = word_popcnt ? popcnt_word(n) : __builtin_popcountll(n);
#else
    a->value = __builtin_popcountll(n);
#endif
    a->owner = 0;
    return 1;
}
HELPER(bit_length)
{
    Slot *a = m->top - 1;
    uint64_t n = word_magnitude(a->value);
#ifdef __i386__
    if (word_lzcnt)
        a->value = length_word(n);
    else
#endif
        a->value = n ? 64 - __builtin_clzll(n) : 0;
    a->owner = 0;
    return 1;
}
HELPER(clear_low)
{
    Slot *a = m->top - 1;
    if (a->value == INT64_MIN)
        return 0;
    a->value &= a->value - 1;
    a->owner = 0;
    return 1;
}
HELPER(isolate_low)
{
    Slot *a = m->top - 1;
    if (a->value == INT64_MIN)
        return 0;
    a->value &= -a->value;
    a->owner = 0;
    return 1;
}
HELPER(lshift)
{
    Slot count = *--m->top, *a = m->top - 1;
    if ((uint64_t)count.value >= 64)
        return 0;
    int64_t value = (int64_t)((uint64_t)a->value << count.value);
    if ((value >> count.value) != a->value)
        return 0;
    *a = (Slot){value, 0};
    return 1;
}
HELPER(rshift)
{
    Slot count = *--m->top, *a = m->top - 1;
    if ((uint64_t)count.value >= 64)
        return 0;
    *a = (Slot){a->value >> count.value, 0};
    return 1;
}
HELPER(neg)
{
    Slot *a = m->top - 1;
    if (__builtin_sub_overflow((int64_t)0, a->value, &a->value))
        return 0;
    a->owner = 0;
    return 1;
}
HELPER(inv)
{
    Slot *a = m->top - 1;
    if (a->owner == 1)
        return 0;
    a->value = ~a->value;
    a->owner = 0;
    return 1;
}
HELPER(truth)
{
    Slot *a = m->top - 1;
    a->value = !!a->value;
    a->owner = 1;
    return 1;
}
HELPER(lnot)
{
    Slot *a = m->top - 1;
    a->value = !a->value;
    a->owner = 1;
    return 1;
}
HELPER(poll)
{
    return (__atomic_load_n(m->poll->events, __ATOMIC_RELAXED) & 255) == 0 && --m->poll->remaining;
}
HELPER(jump) { return (uintptr_t)c->target; }
HELPER(jtrue) { return (--m->top)->value ? (uintptr_t)c->target : 1; }
HELPER(jfalse) { return (--m->top)->value ? 1 : (uintptr_t)c->target; }
HELPER(ret)
{
    *m->locals = *--m->top;
    return 1;
}
#undef HELPER
#undef CMP
#undef BITS
#undef CHECKED

static void patch_site(unsigned char *out, uint32_t offset)
{
#if defined(__i386__)
    /* ENDBR32 (4 bytes), then the opcode and ModR/M of LEA disp32(%edi),%eax. */
    memcpy(out + 6, &offset, sizeof(offset));
#elif defined(__arm__)
    memcpy(out + 8, &offset, 4);
#else
    uint32_t a, b;
    memcpy(&a, out, 4);
    memcpy(&b, out + 4, 4);
#ifdef __mips__
    /* The assembler emits target-endian instructions. Patch the low 16 bits
     * of each native instruction word, in LUI/ORI execution order. */
    a |= offset >> 16;
    b |= offset & 65535;
#else
    a |= offset >> 10;
    b |= offset & 1023;
#endif
    memcpy(out, &a, 4);
    memcpy(out + 4, &b, 4);
#endif
}
