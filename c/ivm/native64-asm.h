/* Position-independent instruction fragments, assembled by the host compiler.
 * enter preserves the state pointer in a callee-saved register. During a run
 * of arithmetic operations, the accumulator, stack pointer, IR pointer and
 * condition stay in caller-saved registers. spill publishes them before a
 * helper call or return to the dispatcher. */
#define VM_ASM_FRAGMENT(name, instructions) \
    extern __attribute__((visibility("hidden"))) const unsigned char \
        vm_##name##_start[], vm_##name##_end[]; \
    __asm__(".pushsection .rodata\n.balign 8\nvm_" #name "_start:\n" \
            instructions "\nvm_" #name "_end:\n.popsection\n")

extern __attribute__((visibility("hidden"))) const unsigned char vm_callee[];

#if defined(__x86_64__)
/* rbx = state, rax = accumulator, rdx = stack, rcx = ip, r8 = condition. */
VM_ASM_FRAGMENT(enter, "endbr64\npush %rbx\nmov %rdi,%rbx");
VM_ASM_FRAGMENT(call, "mov %rbx,%rdi\ncall *2(%rip)\njmp 2f\nvm_callee: .quad 0\n2:");
VM_ASM_FRAGMENT(leave, "pop %rbx\nret");
VM_ASM_FRAGMENT(fill, "mov (%rbx),%rax\nmov 8(%rbx),%rdx\nmov 16(%rbx),%rcx\nmov 24(%rbx),%r8");
VM_ASM_FRAGMENT(spill, "mov %rax,(%rbx)\nmov %rdx,8(%rbx)\nmov %rcx,16(%rbx)\nmov %r8,24(%rbx)");
#define VM_ASM_ADV(n) "add $" #n ",%rcx\n"
#define VM_ASM_PUSH "sub $8,%rdx\nmov %rax,(%rdx)\n"
#define VM_ASM_POP "mov (%rdx),%rax\nadd $8,%rdx\n"
#define VM_ASM_BINARY(op) op " (%rdx),%rax\nadd $8,%rdx\n" VM_ASM_ADV(1)
#define VM_ASM_CHECKED(op) "mov (%rdx),%rsi\n" op " %rax,%rsi\nseto %r8b\n" \
                    "movzbq %r8b,%r8\nmov %rsi,%rax\nadd $8,%rdx\n" VM_ASM_ADV(1)
#define VM_ASM_CMP(op) "cmp %rax,(%rdx)\n" op " %r8b\nmovzbq %r8b,%r8\n" \
                "mov 8(%rdx),%rax\nadd $16,%rdx\n" VM_ASM_ADV(1)
VM_ASM_FRAGMENT(bit_or, VM_ASM_BINARY("or"));
VM_ASM_FRAGMENT(bit_and, VM_ASM_BINARY("and"));
VM_ASM_FRAGMENT(bit_xor, VM_ASM_BINARY("xor"));
VM_ASM_FRAGMENT(add, VM_ASM_BINARY("add"));
VM_ASM_FRAGMENT(add_o, VM_ASM_CHECKED("add"));
VM_ASM_FRAGMENT(sub_o, VM_ASM_CHECKED("sub"));
VM_ASM_FRAGMENT(mul_o, VM_ASM_CHECKED("imul"));
VM_ASM_FRAGMENT(cmpeq, VM_ASM_CMP("sete"));
VM_ASM_FRAGMENT(cmplt, VM_ASM_CMP("setl"));
VM_ASM_FRAGMENT(cmpltu, VM_ASM_CMP("setb"));
VM_ASM_FRAGMENT(immed_zero, VM_ASM_PUSH "xor %eax,%eax\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(immed_one, VM_ASM_PUSH "mov $1,%eax\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(immed_char, VM_ASM_PUSH "movsbq 1(%rcx),%rax\n" VM_ASM_ADV(2));
VM_ASM_FRAGMENT(immed_word, VM_ASM_PUSH "mov 1(%rcx),%rax\n" VM_ASM_ADV(9));
VM_ASM_FRAGMENT(dup_top, VM_ASM_PUSH VM_ASM_ADV(1));
VM_ASM_FRAGMENT(push_byte, "movzbq 1(%rcx),%rsi\n" VM_ASM_PUSH "mov (%rdx,%rsi,8),%rax\n" VM_ASM_ADV(2));
VM_ASM_FRAGMENT(pop_top, VM_ASM_POP VM_ASM_ADV(1));
VM_ASM_FRAGMENT(pop_byte, "movzbq 1(%rcx),%rsi\nmov %rax,-8(%rdx,%rsi,8)\n" VM_ASM_POP VM_ASM_ADV(2));
VM_ASM_FRAGMENT(load_word, "mov (%rax),%rax\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(cmpz, "test %rax,%rax\nsete %r8b\nmovzbq %r8b,%r8\n" VM_ASM_POP VM_ASM_ADV(1));
VM_ASM_FRAGMENT(jcondfar, "mov 1(%rcx),%rsi\n" VM_ASM_ADV(9) "test %r8,%r8\ncmovnz %rsi,%rcx");
VM_ASM_FRAGMENT(jumpfar, "mov 1(%rcx),%rcx");
#elif defined(__aarch64__)
/* x19 = state, x9 = accumulator, x10 = stack, x11 = ip, x12 = condition. */
VM_ASM_FRAGMENT(enter, "hint #34\nstp x19,x30,[sp,#-16]!\nmov x19,x0");
VM_ASM_FRAGMENT(call, "mov x0,x19\nldr x16,1f\nblr x16\nb 2f\n1:\nvm_callee: .quad 0\n2:");
VM_ASM_FRAGMENT(leave, "ldp x19,x30,[sp],#16\nret");
VM_ASM_FRAGMENT(fill, "ldp x9,x10,[x19]\nldp x11,x12,[x19,#16]");
VM_ASM_FRAGMENT(spill, "stp x9,x10,[x19]\nstp x11,x12,[x19,#16]");
#define VM_ASM_ADV(n) "add x11,x11,#" #n "\n"
#define VM_ASM_PUSH "str x9,[x10,#-8]!\n"
#define VM_ASM_POP "ldr x9,[x10],#8\n"
#define VM_ASM_BINARY(op) "ldr x13,[x10],#8\n" op " x9,x13,x9\n" VM_ASM_ADV(1)
#define VM_ASM_CMP(cond) "ldr x13,[x10],#8\ncmp x13,x9\ncset x12," cond "\n" VM_ASM_POP VM_ASM_ADV(1)
VM_ASM_FRAGMENT(bit_or, VM_ASM_BINARY("orr"));
VM_ASM_FRAGMENT(bit_and, VM_ASM_BINARY("and"));
VM_ASM_FRAGMENT(bit_xor, VM_ASM_BINARY("eor"));
VM_ASM_FRAGMENT(add, VM_ASM_BINARY("add"));
VM_ASM_FRAGMENT(add_o, VM_ASM_BINARY("adds") "cset x12,vs");
VM_ASM_FRAGMENT(sub_o, VM_ASM_BINARY("subs") "cset x12,vs");
VM_ASM_FRAGMENT(mul_o, "ldr x13,[x10],#8\nsmulh x14,x13,x9\nmul x9,x13,x9\n"
                "cmp x14,x9,asr #63\ncset x12,ne\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(cmpeq, VM_ASM_CMP("eq"));
VM_ASM_FRAGMENT(cmplt, VM_ASM_CMP("lt"));
VM_ASM_FRAGMENT(cmpltu, VM_ASM_CMP("lo"));
VM_ASM_FRAGMENT(immed_zero, VM_ASM_PUSH "mov x9,xzr\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(immed_one, VM_ASM_PUSH "mov x9,#1\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(immed_char, VM_ASM_PUSH "ldrsb x9,[x11,#1]\n" VM_ASM_ADV(2));
VM_ASM_FRAGMENT(immed_word, VM_ASM_PUSH "ldur x9,[x11,#1]\n" VM_ASM_ADV(9));
VM_ASM_FRAGMENT(dup_top, VM_ASM_PUSH VM_ASM_ADV(1));
VM_ASM_FRAGMENT(push_byte, "ldrb w13,[x11,#1]\n" VM_ASM_PUSH "ldr x9,[x10,x13,lsl #3]\n" VM_ASM_ADV(2));
VM_ASM_FRAGMENT(pop_top, VM_ASM_POP VM_ASM_ADV(1));
VM_ASM_FRAGMENT(pop_byte, "ldrb w13,[x11,#1]\nsub x13,x13,#1\nstr x9,[x10,x13,lsl #3]\n" VM_ASM_POP VM_ASM_ADV(2));
VM_ASM_FRAGMENT(load_word, "ldr x9,[x9]\n" VM_ASM_ADV(1));
VM_ASM_FRAGMENT(cmpz, "cmp x9,#0\ncset x12,eq\n" VM_ASM_POP VM_ASM_ADV(1));
VM_ASM_FRAGMENT(jcondfar, "ldur x13,[x11,#1]\n" VM_ASM_ADV(9) "cmp x12,#0\ncsel x11,x13,x11,ne");
VM_ASM_FRAGMENT(jumpfar, "ldur x11,[x11,#1]");
#endif
#undef VM_ASM_FRAGMENT
#undef VM_ASM_ADV
#undef VM_ASM_PUSH
#undef VM_ASM_POP
#undef VM_ASM_CMP
#undef VM_ASM_BINARY

#undef VM_ASM_CHECKED
