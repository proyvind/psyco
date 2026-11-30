/* FunctionType takes globals and derives builtins from their current contents.
 * Reproduce the source function's captured builtins even after rebinding.
 * Both functions are fresh. Transferring their owned references also preserves
 * CPython's per-thread reference accounting on free-threaded builds. */
static PyObject *copy_function(PyObject *module, PyObject *args)
{
    PyObject *constructor_args, *builtins;
    if (!PyArg_ParseTuple(args, "O!O", &PyTuple_Type, &constructor_args, &builtins))
        return NULL;
    PyFunctionObject *copy = (PyFunctionObject *)PyObject_CallObject(
        (PyObject *)&PyFunction_Type, constructor_args);
    if (!copy || copy->func_builtins == builtins)
        return (PyObject *)copy;

    PyObject *globals = Py_BuildValue("{s:O}", "__builtins__", builtins);
    if (!globals) {
        Py_DECREF(copy);
        return NULL;
    }
    PyFunctionObject *donor = (PyFunctionObject *)PyFunction_New(
        PyTuple_GET_ITEM(constructor_args, 0), globals);
    Py_DECREF(globals);
    if (!donor) {
        Py_DECREF(copy);
        return NULL;
    }
#ifdef Py_GIL_DISABLED
    Py_BEGIN_CRITICAL_SECTION2(copy, donor);
#endif
    PyObject *previous = copy->func_builtins;
    copy->func_builtins = donor->func_builtins;
    donor->func_builtins = previous;
#ifdef Py_GIL_DISABLED
    Py_END_CRITICAL_SECTION2();
#endif
    Py_DECREF(donor);
    return (PyObject *)copy;
}
