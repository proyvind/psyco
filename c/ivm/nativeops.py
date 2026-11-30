"""Derive native block helpers and operand widths from the IVM generator output."""
from __future__ import with_statement
import os
import re


# Match the instruction descriptions, so regenerated opcode numbering is safe.
fragments = dict((name, name) for name in
                 ('add', 'add_o', 'sub_o', 'mul_o', 'cmpeq', 'cmplt', 'cmpltu', 'cmpz'))
fragments.update({
    'or': 'bit_or', 'and': 'bit_and', 'xor': 'bit_xor', 'load4': 'load_word',
    'immed(0)': 'immed_zero', 'immed(1)': 'immed_one',
    'immed(char)': 'immed_char', 'immed(int)': 'immed_word',
    's_push(0)': 'dup_top', 's_push(1:255)': 'push_byte',
    's_pop(0)': 'pop_top', 's_pop(1:255)': 'pop_byte',
    'jcondfar(indirect(word_t))': 'jcondfar', 'jumpfar(indirect(word_t))': 'jumpfar',
})


def generate_native_ops(directory):
    with open(os.path.join(directory, 'insns-switch.i')) as f:
        source = f.read()
    pattern = r'case (\d+):  /\* (.*?) \*/\s*(\{.*?\})\s*continue;'
    cases = re.findall(pattern, source, re.S)
    if not cases or len(cases) != source.count('case '):
        raise ValueError('unrecognized IVM instruction definitions')
    lines = ['/* Generated from insns-switch.i by nativeops.py. */\n']
    entries = ['    {NULL, 0, 1, NULL, NULL}']
    for num, name, body in cases:
        if int(num) != len(entries):
            raise ValueError('non-contiguous IVM opcodes')
        widths = re.findall(r'bytecode_next\((\w+)\)', body)
        size = '1' + ''.join(' + sizeof(%s)' % w for w in widths)
        # A callback may re-enter the specializer and patch the continuation.
        stop = bool(re.search(r'impl_(jcond|jump|cbuild|ret\(|vmcall|ccall|'
                              r'decref\(|exitframe)', body))
        lines.append('/* %s */\nVM_OP_BEGIN(%s)\n%s\nVM_OP_END\n' %
                     (name, num, body))
        fragment = fragments.get(name[1:-1])
        bounds = 'NULL, NULL'
        if fragment:
            bounds = 'vm_%s_start, vm_%s_end' % (fragment, fragment)
        entries.append('    {vm_op_%s, %s, %d, %s}' % (num, size, stop, bounds))
    lines.append('static const vm_operation vm_ops[] = {\n%s\n};\n' %
                 ',\n'.join(entries))
    target = os.path.join(directory, 'native-ops.i')
    content = '\n'.join(lines)
    if os.path.exists(target):
        with open(target) as f:
            if f.read() == content:
                return
    with open(target, 'w') as f:
        f.write(content)
