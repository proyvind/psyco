/* A leaf takes the unboxed bits of its argument, the constants, and an
 * output word. No operand can escape, so intermediate results need no tags.
 * Only emit trees whose final operation produces a new numeric value. */
enum { SCALAR_OPS = 32, SCALAR_REGS = 4, SCALAR_BYTES = 16 * SCALAR_OPS + 32 };

static void scalar_word(unsigned char **out, uint32_t word)
{
    memcpy(*out, &word, sizeof(word));
    *out += sizeof(word);
}

static size_t scalar_code(unsigned char *buf, const Instruction *ins, int count, int floating)
{
    if (count < 4 || count > SCALAR_OPS || strcmp(ins[count - 1].op->name, "ret"))
        return 0;
    unsigned char *out = buf;
    memcpy(out, vm_entry_start, FRAGMENT_SIZE(entry));
    out += FRAGMENT_SIZE(entry);
    int depth = 0;
    for (int i = 0; i < count - 1; i++) {
        const char *name = ins[i].op->name;
        int load = !strcmp(name, "load");
        if (load || !strcmp(name, "constant")) {
            if ((load && ins[i].arg) || depth == SCALAR_REGS || i == count - 2)
                return 0;
#ifdef __x86_64__
            /* r8-r11 carry integers, xmm0-xmm3 carry floating point. */
            if (floating)
                *out++ = load ? 0x66 : 0xf2;
            if (load || !floating)
                *out++ = floating ? 0x48 : 0x4c;
            if (floating)
                *out++ = 0x0f;
            *out++ = floating ? (load ? 0x6e : 0x10) : 0x8b;
            *out++ = (load ? 0xc7 : 0x86) | (depth << 3);
            if (!load)
                scalar_word(&out, (uint32_t)ins[i].arg * sizeof(Slot));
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
        } else {
            *out++ = 0x4d;
            if (mul)
                *out++ = 0x0f;
            *out++ = add ? 0x03 : sub ? 0x2b : 0xaf;
        }
        *out++ = 0xc0 | (left << 3) | right;
        if (!floating) {
            /* jno success; xor eax,eax; ret */
            memcpy(out, "\x71\x03\x31\xc0\xc3", 5);
            out += 5;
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
