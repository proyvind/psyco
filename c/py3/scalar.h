/* A leaf takes the unboxed bits of its argument, the constants, and an
 * output word. No operand can escape, so intermediate results need no tags.
 * Only emit trees whose final operation produces a new numeric value. */
enum { SCALAR_OPS = 32, SCALAR_BYTES = 16 * SCALAR_OPS + 32 };

static void scalar_word(unsigned char **out, uint32_t word)
{
    memcpy(*out, &word, sizeof(word));
    *out += sizeof(word);
}

#ifdef __x86_64__
#include "scalar-x86.h"
_Static_assert(X64_APX_REGS >= SCALAR_OPS / 2, "maximum depth of a binary expression");
#endif

static size_t scalar_code(unsigned char *buf, const Instruction *ins, int count, int floating, int *pair)
{
#define COPY_LEAF(index, opcode, leaf) \
    if (ins[index].op->begin == vm_##opcode##_start) { \
        memcpy(buf, vm_##leaf##_start, FRAGMENT_SIZE(leaf)); \
        return FRAGMENT_SIZE(leaf); \
    }
    if (!floating && count == 3 && ins[0].op->begin == vm_load_start && ins[0].arg == 0 &&
        ins[2].op->begin == vm_ret_start) {
        COPY_LEAF(1, bit_count, leaf_bit_count)
        COPY_LEAF(1, popcnt, leaf_popcnt)
        COPY_LEAF(1, bit_length, leaf_bit_length)
        COPY_LEAF(1, clear_low, leaf_clear_low)
        COPY_LEAF(1, isolate_low, leaf_isolate_low)
#ifdef __x86_64__
        COPY_LEAF(1, lzcnt, leaf_lzcnt)
        COPY_LEAF(1, blsr, leaf_blsr)
        COPY_LEAF(1, blsi, leaf_blsi)
#endif
    }
    if (!floating && count == 4 && ins[0].op->begin == vm_load_start && ins[0].arg == 0 &&
        ins[1].op->begin == vm_load_start && ins[1].arg == 1 && ins[3].op->begin == vm_ret_start) {
        *pair = 1;
        COPY_LEAF(2, add, pair_add)
        COPY_LEAF(2, sub, pair_sub)
        COPY_LEAF(2, mul, pair_mul)
        COPY_LEAF(2, bitand, pair_bitand)
        COPY_LEAF(2, bitor, pair_bitor)
        COPY_LEAF(2, bitxor, pair_bitxor)
        COPY_LEAF(2, rshift, pair_rshift)
        COPY_LEAF(2, lshift, pair_lshift)
#ifdef __x86_64__
        COPY_LEAF(2, sarx, pair_sarx)
        COPY_LEAF(2, shlx, pair_shlx)
#endif
        *pair = 0;
    }
#undef COPY_LEAF
    if (count < 4 || count > SCALAR_OPS || strcmp(ins[count - 1].op->name, "ret"))
        return 0;
    unsigned char *out = buf;
    memcpy(out, vm_entry_start, FRAGMENT_SIZE(entry));
    out += FRAGMENT_SIZE(entry);
    int depth = 0, limit = 4;
#ifdef __x86_64__
    if (!floating)
        limit = word_apx ? X64_APX_REGS : X64_BASE_REGS;
#endif
    for (int i = 0; i < count - 1; i++) {
        const char *name = ins[i].op->name;
        int load = !strcmp(name, "load");
        if (load || !strcmp(name, "constant")) {
            if ((load && ins[i].arg) || depth == limit || i == count - 2)
                return 0;
#ifdef __x86_64__
            if (!floating) {
                unsigned dst = scalar_x86_regs[depth];
                unsigned char *fused = load && i + 2 < count - 1
                    ? scalar_x86_pair(out, &ins[i], dst) : NULL;
                if (fused) {
                    out = fused;
                    i += 2;
                } else
                    out = scalar_x86_op(out, 0x8b, dst, load ? 7 : 6, load ? -1 : ins[i].arg);
            } else {
                *out++ = load ? 0x66 : 0xf2;
                if (load)
                    *out++ = 0x48;
                *out++ = 0x0f;
                *out++ = load ? 0x6e : 0x10;
                *out++ = (load ? 0xc7 : 0x86) | (depth << 3);
                if (!load)
                    scalar_word(&out, (uint32_t)ins[i].arg * sizeof(Slot));
            }
#else
            /* x3-x6 / d3-d6 are the expression stack. */
            unsigned rd = 3 + depth;
            if (load)
                scalar_word(&out, (floating ? 0x9e670000u : 0xaa0003e0u) | rd);
            else {
                unsigned offset = (unsigned)ins[i].arg * (sizeof(Slot) / 8);
                if (offset >= 4096)
                    return 0;
                scalar_word(&out, (floating ? 0xfd400020u : 0xf9400020u) | offset << 10 | rd);
            }
#endif
            depth++;
            continue;
        }
        if (depth < 2)
            return 0;
        if (floating) {
            if (*name != 'f')
                return 0;
            name++;
        }
        int add = !strcmp(name, "add"), sub = !strcmp(name, "sub"), mul = !strcmp(name, "mul");
        if (!add && !sub && !mul)
            return 0;
        int left = depth - 2, right = depth - 1;
#ifdef __x86_64__
        if (floating) {
            *out++ = 0xf2;
            *out++ = 0x0f;
            *out++ = add ? 0x58 : sub ? 0x5c : 0x59;
            *out++ = 0xc0 | (left << 3) | right;
        } else {
            out = scalar_x86_op(out, add ? 0x03 : sub ? 0x2b : 0xaf,
                                scalar_x86_regs[left], scalar_x86_regs[right], -1);
            out = scalar_overflow_guard(out);
        }
#else
        unsigned lhs = left + 3, rhs = right + 3, operands = (rhs << 16) | (lhs << 5) | lhs;
        if (floating)
            scalar_word(&out, (add ? 0x1e602800u : sub ? 0x1e603800u : 0x1e600800u) | operands);
        else {
            if (mul) {
                scalar_word(&out, 0x9b407c07u | (rhs << 16) | (lhs << 5)); /* smulh x7,lhs,rhs */
                scalar_word(&out, 0x9b007c00u | operands);
                scalar_word(&out, 0xeb80fcffu | (lhs << 16)); /* cmp x7,lhs,asr #63 */
            } else
                scalar_word(&out, (add ? 0xab000000u : 0xeb000000u) | operands);
            scalar_word(&out, mul ? 0x54000060u : 0x54000067u); /* b.eq / b.vc +12 */
            scalar_word(&out, 0x52800000u);
            scalar_word(&out, 0xd65f03c0u);
        }
#endif
        depth--;
    }
    if (depth != 1)
        return 0;
#ifdef __x86_64__
    if (floating) {
        memcpy(out, "\xf2\x0f\x11\x02", 4);
        out += 4;
    } else {
        memcpy(out, "\x4c\x89\x02", 3);
        out += 3;
    }
    memcpy(out, "\xb8\x01\x00\x00\x00\xc3", 6);
    out += 6;
#else
    scalar_word(&out, floating ? 0xfd000043u : 0xf9000043u);
    scalar_word(&out, 0x52800020u);
    scalar_word(&out, 0xd65f03c0u);
#endif
    return (size_t)(out - buf);
}
