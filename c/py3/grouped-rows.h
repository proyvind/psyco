/* The result is private until every guard succeeds. Never advance a caller's
 * iterator on a speculative path: replay must start from the same input. */
#ifndef Py_GIL_DISABLED
static int string_keys(PyObject *dict)
{
    if (!PyDict_CheckExact(dict))
        return 0;
    Py_ssize_t pos = 0;
    PyObject *key, *value;
    while (PyDict_Next(dict, &pos, &key, &value))
        if (!PyUnicode_CheckExact(key))
            return 0;
    return 1;
}

static int builtin_int_binding(PyObject *globals, PyObject *builtins)
{
    if (!string_keys(globals))
        return 0;
    PyObject *binding = PyDict_GetItemString(globals, "int");
    if (!binding && string_keys(builtins))
        binding = PyDict_GetItemString(builtins, "int");
    return binding == (PyObject *)&PyLong_Type;
}

/* Accept the short ASCII subset of int(text, 10). Long inputs, Unicode
 * digits and invalid separators resume at the original conversion. */
static inline int decimal_space(unsigned ch)
{
    return ch == ' ' || (ch >= '\t' && ch <= '\r');
}

static int formatted_decimal(const Py_UCS1 *s, Py_ssize_t n, int64_t *out)
{
    if (n > 64)
        return 0;
    Py_ssize_t i = 0;
    while (i < n && decimal_space(s[i]))
        i++;
    while (i < n && decimal_space(s[n - 1]))
        n--;
    if (i == n)
        return 0;
    int negative = s[i] == '-';
    i += negative || s[i] == '+';
    if (i == n)
        return 0;
    int64_t value = 0;
    unsigned digits = 0;
    for (; i < n; i++) {
        unsigned digit = (unsigned)s[i] - '0';
        if (digit > 9 || ++digits > 18)
            return 0;
        value = 10 * value + digit;
        if (i + 1 < n && s[i + 1] == '_') {
            i++;
            if (i + 1 == n)
                return 0;
        }
    }
    *out = negative ? -value : value;
    return 1;
}

static int decimal_word(PyObject *text, int64_t *out)
{
    if (!PyUnicode_CheckExact(text) || !PyUnicode_IS_COMPACT_ASCII(text))
        return 0;
    Py_ssize_t n = PyUnicode_GET_LENGTH(text);
    if (!n)
        return 0;
    const Py_UCS1 *s = PyUnicode_1BYTE_DATA(text);
    if (n > 18)
        return formatted_decimal(s, n, out);
    int negative = s[0] == '-';
    Py_ssize_t i = negative || s[0] == '+';
    if (i == n)
        return 0;
    int64_t value = 0;
    for (; i < n; i++) {
        unsigned digit = (unsigned)s[i] - '0';
        if (digit > 9)
            return formatted_decimal(s, n, out);
        value = 10 * value + digit;
    }
    *out = negative ? -value : value;
    return 1;
}

static inline int plain_rows(PyObject *obj)
{
    return PyList_CheckExact(obj) || PyTuple_CheckExact(obj);
}
#endif

static int group_rows(PyObject *rows, PyObject *wanted, PyObject *globals, PyObject *builtins,
                      PollState *poll, PyObject **result)
{
#ifndef Py_GIL_DISABLED
    if (!plain_rows(rows) || !PyUnicode_CheckExact(wanted))
        return 0;
    Py_ssize_t count = PySequence_Fast_GET_SIZE(rows);
    if ((size_t)count >= poll->remaining)
        return 0;
    PyObject *totals = PyDict_New();
    if (!totals)
        return -1;
    int64_t local[32], *sums = local;
    Py_ssize_t used = 0, capacity = 32;
    if (!builtin_int_binding(globals, builtins))
        goto replay;
    /* Dictionary creation above may run GC. All subsequent operands are
     * exact strings or private integers and cannot call back into Python. */
    count = PySequence_Fast_GET_SIZE(rows);
    if ((size_t)count >= poll->remaining)
        goto replay;
    for (Py_ssize_t i = 0; i < count; i++) {
        if (!(i & 63) && (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255))
            goto replay;
        PyObject *row = PySequence_Fast_GET_ITEM(rows, i);
        if (!plain_rows(row) || PySequence_Fast_GET_SIZE(row) != 3)
            goto replay;
        PyObject **cols = PySequence_Fast_ITEMS(row);
        if (!PyUnicode_CheckExact(cols[1]))
            goto replay;
        int match = PyObject_RichCompareBool(cols[1], wanted, Py_EQ);
        if (match < 0)
            goto replay;
        if (!match)
            continue;
        int64_t value;
        if (!PyUnicode_CheckExact(cols[0]) || !decimal_word(cols[2], &value))
            goto replay;
        PyObject *slot = PyDict_GetItemWithError(totals, cols[0]);
        if (slot) {
            Py_ssize_t index = PyLong_AsSsize_t(slot);
            if (__builtin_add_overflow(sums[index], value, sums + index))
                goto replay;
            continue;
        }
        if (PyErr_Occurred())
            goto replay;
        if (used == capacity) {
            if ((size_t)capacity > PY_SSIZE_T_MAX / (2 * sizeof(*sums)))
                goto replay;
            capacity *= 2;
            int64_t *grown = PyMem_Malloc((size_t)capacity * sizeof(*sums));
            if (!grown) {
                PyErr_NoMemory();
                goto replay;
            }
            memcpy(grown, sums, (size_t)used * sizeof(*sums));
            if (sums != local)
                PyMem_Free(sums);
            sums = grown;
        }
        slot = PyLong_FromSsize_t(used);
        if (!slot)
            goto replay;
        int status = PyDict_SetItem(totals, cols[0], slot);
        Py_DECREF(slot);
        if (status < 0)
            goto replay;
        sums[used++] = value;
    }
    /* Keep the first key and insertion order. Replacing existing values is
     * allowed during PyDict_Next. Box the final sum once per key. */
    Py_ssize_t pos = 0;
    PyObject *key, *slot;
    while (PyDict_Next(totals, &pos, &key, &slot)) {
        if (!(pos & 63) && (__atomic_load_n(poll->events, __ATOMIC_RELAXED) & 255))
            goto replay;
        PyObject *total = PyLong_FromLongLong(sums[PyLong_AsSsize_t(slot)]);
        if (!total)
            goto replay;
        int status = PyDict_SetItem(totals, key, total);
        Py_DECREF(total);
        if (status < 0)
            goto replay;
    }
    if (sums != local)
        PyMem_Free(sums);
    *result = totals;
    return 1;
replay:
    if (sums != local)
        PyMem_Free(sums);
    Py_DECREF(totals);
    return PyErr_Occurred() ? -1 : 0;
#else
    return 0;
#endif
}
