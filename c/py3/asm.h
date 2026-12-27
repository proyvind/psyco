/* fn(locals, operand_stack, constants, &tstate->eval_breaker).
 * Each slot is a pair of a machine integer and its optional Python owner.
 * Returning zero deoptimizes with the original Python frame untouched. */
#include "../ivm/asm-fragment.h"
#define FRAG VM_ASM_FRAGMENT
#if defined(__x86_64__)
#define GUARD(ok) ok " 1f\nxor %eax,%eax\nret\n1:\n"
#define INDEX "mov $0x12345678,%r8d\n"
#define POP "sub $16,%rsi\nmov (%rsi),%rax\nmov 8(%rsi),%r9\n"
#define PUSH "mov %rax,(%rsi)\nmov %r9,8(%rsi)\nadd $16,%rsi\n"
#define BINARY(op) POP op " %rax,-16(%rsi)\n"
#define INTEGER "movq $0,-8(%rsi)"
#define BOOLTAG "movq $1,-8(%rsi)"
#define TRUTH(cc) cc " %al\nmovzbq %al,%rax\nmov %rax,-16(%rsi)\n" BOOLTAG
#define BITS(op) BINARY(op) "and -8(%rsi),%r9\nand $1,%r9\nmov %r9,-8(%rsi)"
FRAG(entry,"endbr64");
FRAG(load,INDEX "cmpq $-1,8(%rdi,%r8)\n" GUARD("jne") "mov (%rdi,%r8),%rax\nmov 8(%rdi,%r8),%r9\n" PUSH);
FRAG(constant,INDEX "mov (%rdx,%r8),%rax\nmov 8(%rdx,%r8),%r9\n" PUSH);
FRAG(store,INDEX POP "mov %rax,(%rdi,%r8)\nmov %r9,8(%rdi,%r8)");
#define UPDATE_LOCAL(name, op) \
    FRAG(name,INDEX "cmpq $-1,8(%rdi,%r8)\n" GUARD("jne") \
         op " (%rdi,%r8)\n" GUARD("jno") "movq $0,8(%rdi,%r8)")
UPDATE_LOCAL(inc_local,"incq");
UPDATE_LOCAL(dec_local,"decq");
#undef UPDATE_LOCAL
FRAG(copy,INDEX "mov %rsi,%r10\nsub %r8,%r10\nmov (%r10),%rax\nmov 8(%r10),%r9\n" PUSH);
/* Each stack slot belongs to this call. Unaligned SSE2 moves exchange
 * both its value and owner without an implicitly locked memory xchg. */
FRAG(swap,INDEX "neg %r8\nmovdqu (%rsi,%r8),%xmm0\nmovdqu -16(%rsi),%xmm1\n"
                "movdqu %xmm1,(%rsi,%r8)\nmovdqu %xmm0,-16(%rsi)");
/* The register loop uses rax for the counter, r11 for its signed step,
 * rdx for the event word's address, and r10d for the per-call budget. */
FRAG(counter_slot,INDEX "cmpq $-1,8(%rdi,%r8)\n" GUARD("jne")
                  "mov (%rdi,%r8),%rax\nmov (%rcx),%rdx\nmov 8(%rcx),%r10d");
FRAG(counter_step,"movq $0x12345678,%r11");
#define COUNTER_POLL "testb $255,(%rdx)\n" GUARD("jz") "dec %r10d\n" GUARD("jnz")
#define COUNTER_LOOP(name, back_edge) \
    FRAG(name,"test %rax,%rax\njz 2f\n3: add %r11,%rax\n" GUARD("jno") back_edge \
              "4: xor %r9d,%r9d\njmp 5f\n2: mov 8(%rdi,%r8),%r9\n" \
              "5: mov %rax,(%rdi)\nmov %r9,8(%rdi)\nmov $1,%eax\nret")
COUNTER_LOOP(counter_poll_first,COUNTER_POLL "test %rax,%rax\njnz 3b\n");
COUNTER_LOOP(counter_test_first,"test %rax,%rax\njz 4f\n" COUNTER_POLL "jmp 3b\n");
#undef COUNTER_LOOP
#undef COUNTER_POLL
FRAG(drop,"sub $16,%rsi");
FRAG(add,BINARY("add") GUARD("jno") INTEGER);
FRAG(sub,BINARY("sub") GUARD("jno") INTEGER);
FRAG(mul,POP "imul -16(%rsi),%rax\n" GUARD("jno") "mov %rax,-16(%rsi)\n" INTEGER);
#define FLOAT_OP(n,op) FRAG(n,"sub $16,%rsi\nmovsd -16(%rsi),%xmm0\n" op " (%rsi),%xmm0\nmovsd %xmm0,-16(%rsi)\n" INTEGER)
/* Integers in [-2**53, 2**53) convert exactly. Outside that range
 * replay with CPython so division retains its bigint rounding semantics. */
#define TO_DOUBLE(n,slot) FRAG(n,"mov " slot "(%rsi),%rax\nmov %rax,%r8\nsar $53,%r8\n" \
    "inc %r8\ncmp $1,%r8\n" GUARD("jbe") "cvtsi2sdq %rax,%xmm0\nmovsd %xmm0," slot "(%rsi)\n")
TO_DOUBLE(float_top,"-16"); TO_DOUBLE(float_left,"-32");
#undef TO_DOUBLE
FLOAT_OP(fadd,"addsd"); FLOAT_OP(fsub,"subsd"); FLOAT_OP(fmul,"mulsd");
FRAG(fdiv,"mov -16(%rsi),%r8\nshl $1,%r8\n" GUARD("jnz") "sub $16,%rsi\nmovsd -16(%rsi),%xmm0\ndivsd (%rsi),%xmm0\nmovsd %xmm0,-16(%rsi)\n" INTEGER);
FRAG(fneg,"btcq $63,-16(%rsi)\n" INTEGER);
FRAG(bitand,BITS("and"));
FRAG(bitor,BITS("or"));
FRAG(bitxor,BITS("xor"));
FRAG(neg,"negq -16(%rsi)\n" GUARD("jno") INTEGER);
FRAG(inv,"cmpq $1,-8(%rsi)\n" GUARD("jne") "notq -16(%rsi)\n" INTEGER);
#define COMP(name,cc) FRAG(name,BINARY("cmp") TRUTH(cc))
COMP(eq,"sete"); COMP(ne,"setne"); COMP(lt,"setl"); COMP(le,"setle"); COMP(gt,"setg"); COMP(ge,"setge");
/* The consuming branch reads the flags from the comparison directly. */
FRAG(test_local,INDEX "cmpq $-1,8(%rdi,%r8)\n" GUARD("jne") "cmpq $0,(%rdi,%r8)");
FRAG(compare_constant,INDEX "sub $16,%rsi\nmov (%rdx,%r8),%rax\ncmp %rax,(%rsi)");
/* [left, right] -> [right], leaving flags for left compared to right. */
FRAG(compare_keep_right,"sub $16,%rsi\nmov -16(%rsi),%rax\nmov (%rsi),%r10\n"
                        "mov 8(%rsi),%r9\nmov %r10,-16(%rsi)\nmov %r9,-8(%rsi)\ncmp %r10,%rax");
FRAG(compare_flags,"mov -16(%rsi),%rax\nsub $32,%rsi\ncmp %rax,(%rsi)");
#define FLAG_BRANCH(name, opcode) FRAG(branch_##name,".byte 0x0f," opcode "\n.long 0")
FLAG_BRANCH(eq,"0x84"); FLAG_BRANCH(ne,"0x85"); FLAG_BRANCH(lt,"0x8c");
FLAG_BRANCH(le,"0x8e"); FLAG_BRANCH(gt,"0x8f"); FLAG_BRANCH(ge,"0x8d");
#undef FLAG_BRANCH
FRAG(truth,"cmpq $0,-16(%rsi)\n" TRUTH("setne"));
FRAG(lnot,"cmpq $0,-16(%rsi)\n" TRUTH("sete"));
FRAG(poll,"mov (%rcx),%r8\ntestb $255,(%r8)\n" GUARD("jz") "subl $1,8(%rcx)\n" GUARD("jnz"));
FRAG(jump,".byte 0xe9\n.long 0");
FRAG(jfalse,POP "test %rax,%rax\n.byte 0x0f,0x84\n.long 0");
FRAG(jtrue,POP "test %rax,%rax\n.byte 0x0f,0x85\n.long 0");
FRAG(ret,POP "mov %rax,(%rdi)\nmov %r9,8(%rdi)\nmov $1,%eax\nret");
#elif defined(__aarch64__)
#define GUARD(ok) "b." ok " 1f\nmov w0,wzr\nret\n1:\n"
#define INDEX "movz w8,#0\n"
#define POP "ldp x9,x14,[x1,#-16]!\n"
#define PUSH "stp x9,x14,[x1],#16\n"
#define BINARY "ldp x9,x14,[x1,#-16]!\nldp x10,x15,[x1,#-16]\n"
#define SAVE "stp x10,x15,[x1,#-16]"
#define INTEGER "mov x15,xzr\n" SAVE
#define BOOLTAG "mov x15,#1\n" SAVE
#define BITS(op) BINARY op " x10,x10,x9\nand x15,x14,x15\nand x15,x15,#1\n" SAVE
FRAG(entry,"hint #34");
FRAG(load,INDEX "add x8,x0,x8\nldp x9,x14,[x8]\ncmn x14,#1\n" GUARD("ne") PUSH);
FRAG(constant,INDEX "add x8,x2,x8\nldp x9,x14,[x8]\n" PUSH);
FRAG(store,INDEX "add x8,x0,x8\n" POP "stp x9,x14,[x8]");
#define UPDATE_LOCAL(name, op) \
    FRAG(name,INDEX "add x8,x0,x8\nldp x9,x14,[x8]\ncmn x14,#1\n" GUARD("ne") \
         op " x9,x9,#1\n" GUARD("vc") "stp x9,xzr,[x8]")
UPDATE_LOCAL(inc_local,"adds");
UPDATE_LOCAL(dec_local,"subs");
#undef UPDATE_LOCAL
/* x9 holds the signed counter, x12 the step, x10 the address of the event
 * word and w11 the poll budget. Keep the incoming owner for zero trips. */
FRAG(counter_slot,INDEX "add x8,x0,x8\nldp x9,x14,[x8]\ncmn x14,#1\n" GUARD("ne")
                  "ldr x10,[x3]\nldr w11,[x3,#8]");
FRAG(counter_step,"movz w12,#0\nmovk w12,#0,lsl #16\nsxtw x12,w12");
#define COUNTER_POLL "ldarb w13,[x10]\ncbnz w13,5f\nsubs w11,w11,#1\nb.eq 5f\n"
#define COUNTER_LOOP(name, back_edge) \
    FRAG(name,"cbz x9,4f\n2: adds x9,x9,x12\nb.vs 5f\n" back_edge \
              "3: mov x14,xzr\n4: stp x9,x14,[x0]\nmov w0,#1\nret\n5: mov w0,wzr\nret")
COUNTER_LOOP(counter_poll_first,COUNTER_POLL "cbnz x9,2b\n");
COUNTER_LOOP(counter_test_first,"cbz x9,3f\n" COUNTER_POLL "b 2b\n");
#undef COUNTER_LOOP
#undef COUNTER_POLL
FRAG(copy,INDEX "sub x8,x1,x8\nldp x9,x14,[x8]\n" PUSH);
FRAG(swap,INDEX "sub x8,x1,x8\nldp x9,x14,[x8]\nldp x10,x15,[x1,#-16]\nstp x9,x14,[x1,#-16]\nstp x10,x15,[x8]");
FRAG(drop,"sub x1,x1,#16");
FRAG(add,BINARY "adds x10,x10,x9\n" GUARD("vc") INTEGER);
FRAG(sub,BINARY "subs x10,x10,x9\n" GUARD("vc") INTEGER);
FRAG(mul,BINARY "smulh x11,x10,x9\nmul x10,x10,x9\ncmp x11,x10,asr #63\n" GUARD("eq") INTEGER);
#define FLOAT_OP(n,op) FRAG(n,"ldr d0,[x1,#-16]!\nldr d1,[x1,#-16]\n" op " d0,d1,d0\nstr d0,[x1,#-16]\nstr xzr,[x1,#-8]")
#define TO_DOUBLE(n,slot) FRAG(n,"ldr x8,[x1,#" slot "]\nasr x9,x8,#53\nadd x9,x9,#1\n" \
    "cmp x9,#1\n" GUARD("ls") "scvtf d0,x8\nstr d0,[x1,#" slot "]")
TO_DOUBLE(float_top,"-16"); TO_DOUBLE(float_left,"-32");
#undef TO_DOUBLE
FLOAT_OP(fadd,"fadd"); FLOAT_OP(fsub,"fsub"); FLOAT_OP(fmul,"fmul");
FRAG(fdiv,"ldr x8,[x1,#-16]\nands x8,x8,#0x7fffffffffffffff\n" GUARD("ne") "ldr d0,[x1,#-16]!\nldr d1,[x1,#-16]\nfdiv d0,d1,d0\nstr d0,[x1,#-16]\nstr xzr,[x1,#-8]");
FRAG(fneg,"ldr d0,[x1,#-16]\nfneg d0,d0\nstr d0,[x1,#-16]\nstr xzr,[x1,#-8]");
FRAG(bitand,BITS("and")); FRAG(bitor,BITS("orr")); FRAG(bitxor,BITS("eor"));
FRAG(neg,"ldr x9,[x1,#-16]\nnegs x10,x9\n" GUARD("vc") INTEGER);
FRAG(inv,"ldp x9,x14,[x1,#-16]\ncmp x14,#1\n" GUARD("ne") "mvn x10,x9\n" INTEGER);
#define COMP(name,cc) FRAG(name,BINARY "cmp x10,x9\ncset x10," cc "\n" BOOLTAG)
COMP(eq,"eq"); COMP(ne,"ne"); COMP(lt,"lt"); COMP(le,"le"); COMP(gt,"gt"); COMP(ge,"ge");
/* Branch on NZCV directly when the boolean result is consumed immediately. */
FRAG(test_local,INDEX "add x8,x0,x8\nldp x9,x14,[x8]\ncmn x14,#1\n" GUARD("ne") "cmp x9,#0");
FRAG(compare_constant,INDEX "ldr x9,[x2,x8]\nldr x10,[x1,#-16]!\ncmp x10,x9");
FRAG(compare_keep_right,"ldp x9,x14,[x1,#-16]!\nldr x10,[x1,#-16]\n"
                        "stp x9,x14,[x1,#-16]\ncmp x10,x9");
FRAG(compare_flags,"ldr x9,[x1,#-16]\nldr x10,[x1,#-32]\nsub x1,x1,#32\ncmp x10,x9");
#define FLAG_BRANCH(cc) FRAG(branch_##cc,"b." #cc " .")
FLAG_BRANCH(eq); FLAG_BRANCH(ne); FLAG_BRANCH(lt);
FLAG_BRANCH(le); FLAG_BRANCH(gt); FLAG_BRANCH(ge);
#undef FLAG_BRANCH
FRAG(truth,"ldr x9,[x1,#-16]\ncmp x9,#0\ncset x10,ne\n" BOOLTAG);
FRAG(lnot,"ldr x9,[x1,#-16]\ncmp x9,#0\ncset x10,eq\n" BOOLTAG);
FRAG(poll,"ldr x8,[x3]\nldarb w8,[x8]\ncmp w8,#0\n" GUARD("eq") "ldr w8,[x3,#8]\nsubs w8,w8,#1\nstr w8,[x3,#8]\n" GUARD("ne"));
FRAG(jump,"b .");
FRAG(jfalse,POP "cbz x9,.");
FRAG(jtrue,POP "cbnz x9,.");
FRAG(ret,POP "stp x9,x14,[x0]\nmov w0,#1\nret");
#endif
#include "word-asm.h"
#undef VM_ASM_FRAGMENT
