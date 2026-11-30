/* Copy-and-patch call sequences. Each site calls its arithmetic helper
 * with the Machine and the corresponding OpCall.
 * Conditional transfers use the destination stored in the OpCall; this
 * works for all code sizes and requires no runtime symbol lookup. */
#include "../ivm/asm-fragment.h"
#if defined(__i386__)
/* SysV i386 cdecl. Saving EDI and reserving the two outgoing arguments
 * aligns ESP to 16 bytes before CALL. A helper may overwrite its arguments,
 * so reload Machine from the incoming stack slot on every call. */
#define I386_LEAVE "addl $8,%esp\npopl %edi\nret"
VM_ASM_FRAGMENT(entry, "endbr32\npushl %edi\nsubl $8,%esp\nmovl 20(%esp),%edi");
VM_ASM_FRAGMENT(site, "endbr32\nleal 0x12345678(%edi),%eax\nmovl %eax,4(%esp)\n"
                      "movl 16(%esp),%edx\nmovl %edx,(%esp)\ncall *(%eax)");
VM_ASM_FRAGMENT(guard, "testl %eax,%eax\njnz 1f\n" I386_LEAVE "\n1:");
VM_ASM_FRAGMENT(transfer, "cmpl $1,%eax\nje 1f\njmp *%eax\n1:");
VM_ASM_FRAGMENT(complete, "movl $1,%eax\n" I386_LEAVE);
#undef I386_LEAVE
#elif defined(__arm__) && __ARM_ARCH >= 6
#define ASM32(s) ".arm\n" s
VM_ASM_FRAGMENT(entry,ASM32("push {r4,r5,r6,lr}\nmov r4,r0\nmov r5,r1"));
VM_ASM_FRAGMENT(site,ASM32("ldr r1,[pc,#0]\nb 1f\n.word 0\n1:\nadd r1,r5,r1\nldr r12,[r1]\nmov r0,r4\nblx r12"));
VM_ASM_FRAGMENT(guard,ASM32("cmp r0,#0\npopeq {r4,r5,r6,pc}"));
VM_ASM_FRAGMENT(transfer,ASM32("cmp r0,#1\nbxne r0"));
VM_ASM_FRAGMENT(complete,ASM32("mov r0,#1\npop {r4,r5,r6,pc}"));
#elif defined(__mips__)
#include <sgidefs.h>
#if _MIPS_SIM == _ABI64
#define SAVE "daddiu $sp,$sp,-32\nsd $ra,24($sp)\nsd $17,16($sp)\nsd $16,8($sp)\n"
#define LOAD_FN "ld $25,0($5)\n"
#define ADD_PTR "daddu $5,$17,$5\n"
#define LEAVE "ld $16,8($sp)\nld $17,16($sp)\nld $ra,24($sp)\njr $ra\ndaddiu $sp,$sp,32"
#elif _MIPS_SIM == _ABIO32
#define SAVE "addiu $sp,$sp,-32\nsw $ra,28($sp)\nsw $17,24($sp)\nsw $16,20($sp)\n"
#define LOAD_FN "lw $25,0($5)\n"
#define ADD_PTR "addu $5,$17,$5\n"
#define LEAVE "lw $16,20($sp)\nlw $17,24($sp)\nlw $ra,28($sp)\njr $ra\naddiu $sp,$sp,32"
#else
#error "MIPS supports o32 and n64"
#endif
#define MIPS(s) ".set push\n.set noreorder\n.set nomips16\n" s "\n.set pop"
VM_ASM_FRAGMENT(entry,MIPS(SAVE "move $16,$4\nmove $17,$5"));
VM_ASM_FRAGMENT(site,MIPS("lui $5,0\nori $5,$5,0\n" ADD_PTR LOAD_FN "jalr $25\nmove $4,$16"));
VM_ASM_FRAGMENT(guard,MIPS("bne $2,$0,1f\nnop\n" LEAVE "\n1:"));
VM_ASM_FRAGMENT(transfer,MIPS("li $8,1\nbeq $2,$8,1f\nnop\njr $2\nnop\n1:"));
VM_ASM_FRAGMENT(complete,MIPS("li $2,1\n" LEAVE));
#elif defined(__sparc__)
#if __SIZEOF_POINTER__ == 8
#define WINDOW "save %sp,-176,%sp"
#define LOAD_FN "ldx [%o1],%g1\n"
#define BR_NOT_ZERO "bne %xcc,1f\n"
#define BR_ONE "be %xcc,1f\n"
#else
#define WINDOW "save %sp,-96,%sp"
#define LOAD_FN "ld [%o1],%g1\n"
#define BR_NOT_ZERO "bne 1f\n"
#define BR_ONE "be 1f\n"
#endif
VM_ASM_FRAGMENT(entry,WINDOW);
VM_ASM_FRAGMENT(site,"sethi 0,%o1\nor %o1,0,%o1\nadd %i1,%o1,%o1\n" LOAD_FN "jmpl %g1,%o7\nmov %i0,%o0");
VM_ASM_FRAGMENT(guard,"cmp %o0,0\n" BR_NOT_ZERO "nop\nmov 0,%i0\nret\nrestore\n1:");
VM_ASM_FRAGMENT(transfer,"cmp %o0,1\n" BR_ONE "nop\njmp %o0\nnop\n1:");
VM_ASM_FRAGMENT(complete,"mov 1,%i0\nret\nrestore");
#else
#error "unsupported Psyco template architecture"
#endif
#undef VM_ASM_FRAGMENT
