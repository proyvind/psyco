/* The SysV leaf keeps its argument in rdi, constants in rsi, and output
 * pointer in rdx. rax is free until the leaf returns its success flag. */
static const unsigned char scalar_x86_regs[X64_APX_REGS] = {
    8, 9, 10, 11, 0, 1, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25
};

/* slot < 0 selects a register source. Otherwise address constants[slot]
 * through rsi, choosing the shortest displacement that fits. */
static unsigned char *scalar_modrm(unsigned char *out, unsigned reg, unsigned rm, int slot)
{
    unsigned fields = ((reg & 7) << 3) | (rm & 7);
    if (slot < 0)
        *out++ = 0xc0 | fields;
    else if (!slot)
        *out++ = fields;
    else if ((unsigned)slot <= INT8_MAX / sizeof(Slot)) {
        *out++ = 0x40 | fields;
        *out++ = slot * sizeof(Slot);
    } else {
        *out++ = 0x80 | fields;
        scalar_word(&out, (uint32_t)slot * sizeof(Slot));
    }
    return out;
}

static unsigned char *scalar_x86_op(unsigned char *out, unsigned opcode, unsigned reg,
                                    unsigned rm, int slot)
{
    unsigned rex = 8 | ((reg & 8) >> 1) | ((rm & 8) >> 3);
    int map_0f = opcode == 0xaf;  /* IMUL */
    if ((reg | rm) & 16) {
        *out++ = 0xd5;
        *out++ = (map_0f << 7) | ((reg & 16) << 2) | (rm & 16) | rex;
    } else {
        *out++ = 0x40 | rex;
        if (map_0f)
            *out++ = 0x0f;
    }
    *out++ = opcode;
    return scalar_modrm(out, reg, rm, slot);
}

static unsigned char *scalar_overflow_guard(unsigned char *out)
{
    /* jno success; xor eax,eax; ret */
    memcpy(out, "\x71\x03\x31\xc0\xc3", 5);
    return out + 5;
}

/* Fuse x op x and x op constant. The inputs are already in rdi and
 * the constant table. NDD names a separate destination in EVEX.V'vvvv. */
static unsigned char *scalar_x86_pair(unsigned char *out, const Instruction *ins, unsigned dst)
{
    int slot = -1;
    if (ins[1].op->begin == vm_constant_start)
        slot = ins[1].arg;
    else if (ins[1].op->begin != vm_load_start || ins[1].arg)
        return NULL;
    const unsigned char *op = ins[2].op->begin;
    unsigned opcode;
    if (op == vm_add_start) opcode = 0x03;
    else if (op == vm_sub_start) opcode = 0x2b;
    else if (op == vm_mul_start) opcode = 0xaf;
    else return NULL;

    unsigned rm = slot < 0 ? 7 : 6;
    if (word_apx_ndd) {
        *out++ = 0x62;
        *out++ = 0xf4;  /* map 4, both inputs in the low eight registers */
        *out++ = 0x84 | ((~dst & 15) << 3);
        *out++ = 0x10 | ((~dst & 16) >> 1);  /* ND=1, NF=0: preserve overflow check */
        *out++ = opcode;
        out = scalar_modrm(out, 7, rm, slot);
    } else {
        out = scalar_x86_op(out, 0x8b, dst, 7, -1);
        out = scalar_x86_op(out, opcode, dst, rm, slot);
    }
    return scalar_overflow_guard(out);
}
