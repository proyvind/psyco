/* Small public C API differences across the Python 3 series. */
#if PY_VERSION_HEX < 0x030A0000
static inline PyObject *psyco_newref(PyObject *o)
{
    Py_INCREF(o);
    return o;
}
#define Py_NewRef psyco_newref
#endif
#if PY_VERSION_HEX < 0x03050000
static void *psyco_calloc(size_t n, size_t size)
{
    if (size && n > SIZE_MAX / size)
        return NULL;
    void *p = PyMem_Malloc(n * size);
    if (p)
        memset(p, 0, n * size);
    return p;
}
#define PyMem_Calloc psyco_calloc
#endif
