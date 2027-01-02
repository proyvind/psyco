/* Use the same unsigned magnitude and overflow checks in the threaded
 * numeric program and in a one-argument register-only entry point. */
#if defined(__x86_64__)
#define WORD_INPUT "mov -16(%rsi),%rax\n"
#define WORD_RESULT "mov %rax,-16(%rsi)\n" INTEGER
#define LEAF_INPUT "endbr64\nmov %rdi,%rax\n"
#define LEAF_RESULT "mov %rax,(%rdx)\nmov $1,%eax\nret"
#define MAGNITUDE "mov %rax,%r8\nneg %rax\ncmovs %r8,%rax\n"
#define MASK_RANGE "cmpq $1,%rax\n" GUARD("jno")
#else
#define WORD_INPUT "ldr x10,[x1,#-16]\n"
#define WORD_RESULT INTEGER
#define LEAF_INPUT "hint #34\nmov x10,x0\n"
#define LEAF_RESULT "str x10,[x2]\nmov w0,#1\nret"
#define MAGNITUDE "cmp x10,#0\ncneg x10,x10,mi\n"
#define MASK_RANGE "cmp x10,#1\n" GUARD("vc")
#endif
#ifdef PSYCO_SCALAR_ENTRY
#define WORD_OP(n,body) FRAG(n, WORD_INPUT body WORD_RESULT); FRAG(leaf_##n, LEAF_INPUT body LEAF_RESULT)
#else
#define WORD_OP(n,body) FRAG(n, WORD_INPUT body WORD_RESULT)
#endif

#ifdef __x86_64__
WORD_OP(bit_count, MAGNITUDE "xor %r9d,%r9d\ntest %rax,%rax\njz 3f\n2: lea -1(%rax),%r8\n"
                   "inc %r9d\nand %r8,%rax\njnz 2b\n3: mov %r9d,%eax\n");
WORD_OP(popcnt, MAGNITUDE "popcnt %rax,%rax\n");
WORD_OP(bit_length, MAGNITUDE "test %rax,%rax\njz 2f\nbsr %rax,%rax\ninc %eax\n2:\n");
WORD_OP(lzcnt, MAGNITUDE "lzcnt %rax,%rax\nneg %eax\nadd $64,%eax\n");
WORD_OP(clear_low, MASK_RANGE "lea -1(%rax),%r8\nand %r8,%rax\n");
WORD_OP(isolate_low, MASK_RANGE "mov %rax,%r8\nneg %r8\nand %r8,%rax\n");
WORD_OP(blsr, MASK_RANGE "blsr %rax,%rax\n");
WORD_OP(blsi, MASK_RANGE "blsi %rax,%rax\n");

/* rcx carries the poll state. Legacy shifts need CL temporarily. */
#define SHIFT_INPUT POP "cmp $64,%rax\n" GUARD("jb") "mov -16(%rsi),%r8\n"
#define SHIFT_RESULT "mov %r8,-16(%rsi)\n" INTEGER
#define SAVE_COUNT "mov %rcx,%r11\nmov %eax,%ecx\n"
#define RESTORE_COUNT "mov %r11,%rcx\n"
FRAG(rshift, SHIFT_INPUT SAVE_COUNT "sar %cl,%r8\n" RESTORE_COUNT SHIFT_RESULT);
FRAG(lshift, SHIFT_INPUT SAVE_COUNT "shl %cl,%r8\nmov %r8,%r9\nsar %cl,%r9\n" RESTORE_COUNT
             "cmp -16(%rsi),%r9\n" GUARD("je") SHIFT_RESULT);
FRAG(sarx, SHIFT_INPUT "sarx %rax,%r8,%r8\n" SHIFT_RESULT);
FRAG(shlx, SHIFT_INPUT "shlx %rax,%r8,%r8\nsarx %rax,%r8,%r9\ncmp -16(%rsi),%r9\n" GUARD("je") SHIFT_RESULT);
#undef SAVE_COUNT
#undef RESTORE_COUNT
#undef SHIFT_RESULT
#else
WORD_OP(bit_count, MAGNITUDE "mov x11,#0\ncbz x10,3f\n2: sub x9,x10,#1\nadd x11,x11,#1\n"
                   "ands x10,x10,x9\nb.ne 2b\n3: mov x10,x11\n");
WORD_OP(popcnt, MAGNITUDE "fmov d0,x10\ncnt v0.8b,v0.8b\naddv b0,v0.8b\numov w10,v0.b[0]\n");
WORD_OP(bit_length, MAGNITUDE "clz x9,x10\nmov x10,#64\nsub x10,x10,x9\n");
WORD_OP(clear_low, MASK_RANGE "sub x9,x10,#1\nand x10,x10,x9\n");
WORD_OP(isolate_low, MASK_RANGE "neg x9,x10\nand x10,x10,x9\n");
#define SHIFT_INPUT BINARY "cmp x9,#64\n" GUARD("lo")
FRAG(rshift, SHIFT_INPUT "asr x10,x10,x9\n" INTEGER);
FRAG(lshift, SHIFT_INPUT "lsl x11,x10,x9\nasr x12,x11,x9\ncmp x12,x10\n" GUARD("eq") "mov x10,x11\n" INTEGER);
#endif
#ifdef PSYCO_SCALAR_ENTRY
/* Two-argument vectorcall leaves take (left, right, output). */
#ifdef __x86_64__
#define PAIR_INPUT "endbr64\ncmp $64,%rsi\n" GUARD("jb")
#define PAIR_RESULT "mov %rax,(%rdx)\nmov $1,%eax\nret"
FRAG(pair_add, LEAF_INPUT "add %rsi,%rax\n" GUARD("jno") PAIR_RESULT);
FRAG(pair_sub, LEAF_INPUT "sub %rsi,%rax\n" GUARD("jno") PAIR_RESULT);
FRAG(pair_mul, LEAF_INPUT "imul %rsi,%rax\n" GUARD("jno") PAIR_RESULT);
FRAG(pair_bitand, LEAF_INPUT "and %rsi,%rax\n" PAIR_RESULT);
FRAG(pair_bitor, LEAF_INPUT "or %rsi,%rax\n" PAIR_RESULT);
FRAG(pair_bitxor, LEAF_INPUT "xor %rsi,%rax\n" PAIR_RESULT);
FRAG(pair_rshift, PAIR_INPUT "mov %rdi,%rax\nmov %esi,%ecx\nsar %cl,%rax\n" PAIR_RESULT);
FRAG(pair_lshift, PAIR_INPUT "mov %rdi,%rax\nmov %esi,%ecx\nshl %cl,%rax\nmov %rax,%r8\n"
                  "sar %cl,%r8\ncmp %rdi,%r8\n" GUARD("je") PAIR_RESULT);
FRAG(pair_sarx, PAIR_INPUT "sarx %rsi,%rdi,%rax\n" PAIR_RESULT);
FRAG(pair_shlx, PAIR_INPUT "shlx %rsi,%rdi,%rax\nsarx %rsi,%rax,%r8\ncmp %rdi,%r8\n" GUARD("je") PAIR_RESULT);
#else
#define PAIR_INPUT "hint #34\ncmp x1,#64\n" GUARD("lo")
#define PAIR_RESULT "str x9,[x2]\nmov w0,#1\nret"
FRAG(pair_add, "hint #34\nadds x9,x0,x1\n" GUARD("vc") PAIR_RESULT);
FRAG(pair_sub, "hint #34\nsubs x9,x0,x1\n" GUARD("vc") PAIR_RESULT);
FRAG(pair_mul, "hint #34\nmul x9,x0,x1\nsmulh x10,x0,x1\ncmp x10,x9,asr #63\n" GUARD("eq") PAIR_RESULT);
FRAG(pair_bitand, "hint #34\nand x9,x0,x1\n" PAIR_RESULT);
FRAG(pair_bitor, "hint #34\norr x9,x0,x1\n" PAIR_RESULT);
FRAG(pair_bitxor, "hint #34\neor x9,x0,x1\n" PAIR_RESULT);
FRAG(pair_rshift, PAIR_INPUT "asr x9,x0,x1\n" PAIR_RESULT);
FRAG(pair_lshift, PAIR_INPUT "lsl x9,x0,x1\nasr x10,x9,x1\ncmp x10,x0\n" GUARD("eq") PAIR_RESULT);
#endif
#undef PAIR_INPUT
#undef PAIR_RESULT
#endif
#undef SHIFT_INPUT
#undef MAGNITUDE
#undef MASK_RANGE
#undef LEAF_INPUT
#undef LEAF_RESULT
#undef WORD_INPUT
#undef WORD_RESULT
#undef WORD_OP
