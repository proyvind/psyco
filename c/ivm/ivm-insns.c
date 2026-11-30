#include "ivm-insns.h"


#ifdef PSYCO_NATIVE64
DEFINEVAR unsigned long vm_layout_generation = 1;
#endif

#define setlatestopcode(opcode)   (*code = (opcode))
#define INSN_EMIT_opcode(opcode)  (VM_EDIT_OPCODE(), *code++ = (opcode))
#define INSN_EMIT_modified_opcode(opcode, totalargs)                    \
                                  (VM_EDIT_OPCODE(), code[-((int)(totalargs))-1] = (opcode))

#define bytecode_size(T)      sizeof(T)
#define INSN_EMIT_void(arg)   do { /*nothing*/ } while (0)
#define INSN_EMIT_byte(arg)   (*code++ = (code_t)(arg))
#define INSN_EMIT_char(arg)   (*code++ = (code_t)(arg))
#define INSN_EMIT_int(arg)    INSN_EMIT_word_t(arg)
#define INSN_EMIT_word_t(arg) (vm_write_word(code, (word_t)(arg)), code+=sizeof(word_t))
#define INSN_EMIT_placeholder_byte(ppbyte)  (*(ppbyte)=code++)
#define INSN_EMIT_placeholder_long(ppword)  (*(ppword)=code,        \
                                        code+=sizeof(word_t))


#include "prolog/insns-igen.i"
