/* Position-independent templates copied into JIT code pages. */
#define VM_ASM_FRAGMENT(name, instructions) \
    extern __attribute__((visibility("hidden"))) const unsigned char \
        vm_##name##_start[], vm_##name##_end[]; \
    __asm__(".pushsection .rodata\n.balign 8\n" \
            ".globl vm_" #name "_start, vm_" #name "_end\n" \
            ".hidden vm_" #name "_start, vm_" #name "_end\n" \
            "vm_" #name "_start:\n" \
            instructions "\nvm_" #name "_end:\n.popsection\n")
