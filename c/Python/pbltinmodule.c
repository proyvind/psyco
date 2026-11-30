#include "pbltinmodule.h"
#include "../Objects/pabstract.h"
#include "../Objects/pfloatobject.h"
#include "../Objects/pintobject.h"
#include "../Objects/ptupleobject.h"
#include "../Objects/plistobject.h"
#include "../Objects/pstringobject.h"
#include "../Objects/prangeobject.h"

static PyCFunction cimpl_range;
static PyCFunction cimpl_xrange;
static PyCFunction cimpl_chr;
static PyCFunction cimpl_ord;
static PyCFunction cimpl_id;
static PyCFunction cimpl_hash;
static PyCFunction cimpl_min;
static PyCFunction cimpl_max;
static PyCFunction cimpl_sum;
static PyCFunction cimpl_pow;
static PyCFunction cimpl_len;
static PyCFunction cimpl_abs;
static PyCFunction cimpl_apply;
static PyCFunction cimpl_divmod;
static PyCFunction cimpl_iter;

static vinfo_t* get_len_of_range(PsycoObject* po, vinfo_t* lo, vinfo_t* hi
				 /*, vinfo_t* step == 1 currently*/)
{
	/* translated from bltinmodule.c */
	condition_code_t cc = integer_cmp(po, lo, hi, Py_LT);
	if (cc == CC_ERROR)
		return NULL;
	if (runtime_condition_t(po, cc)) {
		vinfo_t* vresult = integer_sub(po, hi, lo, false);
		assert_nonneg(vresult);
		return vresult;
	}
	else
		return psyco_vi_Zero();
}

static vinfo_t* intobj_as_long(PsycoObject* po, vinfo_t* v)
{
	if (Psyco_VerifyType(po, v, &PyInt_Type) == 1)
		return PsycoInt_AS_LONG(po, v);
	else
		return NULL;
}

static bool parse_range_args(PsycoObject* po, vinfo_t* vargs,
			     vinfo_t** iistart, vinfo_t** iilen)
{
	vinfo_t* ilow;
	vinfo_t* ihigh;
	int tuplesize = PsycoTuple_Load(vargs);  /* -1 if unknown */
	
	switch (tuplesize) {
	case 1:
		ihigh = intobj_as_long(po, PsycoTuple_GET_ITEM(vargs, 0));
		if (ihigh == NULL) return false;
		ilow = psyco_vi_Zero();
		vinfo_incref(ihigh);
		break;
	/*case 3:
		istep = intobj_as_long(po, PsycoTuple_GET_ITEM(vargs, 2));
		if (istep == NULL) return NULL;*/
		/* fall through */
	case 2:
		ilow  = intobj_as_long(po, PsycoTuple_GET_ITEM(vargs, 0));
		if (ilow == NULL) return false;
		ihigh = intobj_as_long(po, PsycoTuple_GET_ITEM(vargs, 1));
		if (ihigh == NULL) return false;
		vinfo_incref(ilow);
		vinfo_incref(ihigh);
		break;
	default:
		return false;
	}
	*iilen = get_len_of_range(po, ilow, ihigh);
	vinfo_decref(ihigh, po);
	if (*iilen == NULL) {
		vinfo_decref(ilow, po);
		return false;
	}
	*iistart = ilow;
	return true;
}

static vinfo_t* pbuiltin_range(PsycoObject* po, vinfo_t* vself, vinfo_t* vargs)
{
	vinfo_t* istart;
	vinfo_t* ilen;
	if (parse_range_args(po, vargs, &istart, &ilen)) {
		return PsycoListRange_NEW(po, istart, ilen);
	}
	if (PycException_Occurred(po))
		return NULL;
	return psyco_generic_call(po, cimpl_range,
				  CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vargs);
}

static vinfo_t* pbuiltin_xrange(PsycoObject* po, vinfo_t* vself, vinfo_t* vargs)
{
	vinfo_t* istart;
	vinfo_t* ilen;
	if (parse_range_args(po, vargs, &istart, &ilen)) {
		return PsycoXRange_NEW(po, istart, ilen);
	}
	if (PycException_Occurred(po))
		return NULL;
	return psyco_generic_call(po, cimpl_xrange,
				  CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vargs);
}

static vinfo_t* prange_new(PsycoObject* po, PyTypeObject* type,
			   vinfo_t* vargs, vinfo_t* vkw)
{
	/* for Python >= 2.3, where __builtin__.xrange is a type */
	vinfo_t* istart;
	vinfo_t* ilen;
	psyco_assert(type == &PyRange_Type);   /* no subclassing xrange */
	if (parse_range_args(po, vargs, &istart, &ilen)) {
		return PsycoXRange_NEW(po, istart, ilen);
	}
	if (PycException_Occurred(po))
		return NULL;
	return psyco_generic_call(po, type->tp_new,
				  CfReturnRef|CfPyErrIfNull,
				  "lvv", type, vargs, vkw);
}

/* int and float may share a constructor with subtypes. Keep their
   constructor and keyword semantics unless an exact conversion is known. */
static vinfo_t* pnumber_new(PsycoObject* po, PyTypeObject* type,
			    vinfo_t* args, vinfo_t* kw)
{
	if ((type == &PyInt_Type || type == &PyFloat_Type) &&
	    psyco_knowntobe(kw, 0) && PsycoTuple_Load(args) == 1) {
		vinfo_t* value = PsycoTuple_GET_ITEM(args, 0);
		PyTypeObject* source = Psyco_KnownType(value);
		if (source == type) {
			vinfo_incref(value);
			return value;
		}
		if (source == &PyInt_Type || source == &PyFloat_Type)
			return psyco_generic_call(po,
				type == &PyInt_Type ? PyNumber_Int : PyNumber_Float,
				CfReturnRef|CfPyErrIfNull, "v", value);
	}
	return psyco_generic_call(po, type->tp_new, CfReturnRef|CfPyErrIfNull,
				  "lvv", type, args, kw);
}

static vinfo_t* pbuiltin_chr(PsycoObject* po, vinfo_t* vself, vinfo_t* vargs)
{
	vinfo_t* intval;
	vinfo_t* result;
	condition_code_t cc;
	
	if (PsycoTuple_Load(vargs) != 1)
		goto use_proxy;
	intval = PsycoInt_AsLong(po, PsycoTuple_GET_ITEM(vargs, 0));
	if (intval == NULL)
		return NULL;

	cc = integer_cmp_i(po, intval, 255, Py_GT|COMPARE_UNSIGNED);
	if (cc == CC_ERROR) {
		vinfo_decref(intval, po);
		return NULL;
	}
	if (runtime_condition_f(po, cc)) {
		vinfo_decref(intval, po);
		goto use_proxy;
	}

	result = PsycoCharacter_New(intval);
	vinfo_decref(intval, po);
	return result;

   use_proxy:
	return psyco_generic_call(po, cimpl_chr, CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vargs);
}

static vinfo_t* pbuiltin_ord(PsycoObject* po, vinfo_t* vself, vinfo_t* vobj)
{
	vinfo_t* result;
	if (!PsycoCharacter_Ord(po, vobj, &result))
		return NULL;
	
	if (result != NULL)
		return PsycoInt_FROM_LONG(result);
	
	return psyco_generic_call(po, cimpl_ord, CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vobj);
}

static vinfo_t* pbuiltin_id(PsycoObject* po, vinfo_t* vself, vinfo_t* vobj)
{
#if HAVE_NEGATIVE_IDS   /* Python < 2.5 */
	return PsycoInt_FromLong(vobj);
#else
	/* XXX fall-back for now */
	return psyco_generic_call(po, PyLong_FromVoidPtr,
				  CfReturnRef|CfPyErrIfNull,
				  "v", vobj);
#endif
}

static vinfo_t* pbuiltin_hash(PsycoObject* po, vinfo_t* vself, vinfo_t* vobj)
{
	vinfo_t* result;

	result = PsycoObject_Hash(po, vobj);
	if (result != NULL)
		result = PsycoInt_FROM_LONG(result);
	return result;
}

static vinfo_t* pbuiltin_len(PsycoObject* po, vinfo_t* vself, vinfo_t* vobj)
{
	vinfo_t* result;
	result = PsycoObject_Size(po, vobj);
	if (result != NULL)
		result = PsycoInt_FROM_LONG(result);
	return result;
}

static vinfo_t* pbuiltin_abs(PsycoObject* po, vinfo_t* vself, vinfo_t* vobj)
{
	return PsycoNumber_Absolute(po, vobj);
}

static vinfo_t* pbuiltin_apply(PsycoObject* po, vinfo_t* vself, vinfo_t* vargs)
{
	vinfo_t* alist = NULL;
	vinfo_t* kwdict = NULL;
	vinfo_t* retval;
	int tuplesize = PsycoTuple_Load(vargs);  /* -1 if unknown */
	PyTypeObject* argt;
	vinfo_t* t = NULL;

	switch (tuplesize) {
	case 3:
		kwdict = PsycoTuple_GET_ITEM(vargs, 2);
		if (Psyco_VerifyType(po, kwdict, &PyDict_Type) != true) {
			/* 'kwdict' is not a dictionary */
			break;
		}
		/* fall through */
	case 2:
		alist = PsycoTuple_GET_ITEM(vargs, 1);
		argt = Psyco_NeedType(po, alist);
		if (argt == NULL)
			return NULL;
		if (!PyType_TypeCheck(argt, &PyTuple_Type)) {
			/* 'alist' is not a tuple */
			if (!PsycoSequence_Check(argt))
				break;  /* give up */
			t = PsycoSequence_Tuple(po, alist);
			if (t == NULL)
				break;  /* give up */
			alist = t;
		}
		/* fall through */
	case 1:
		retval = PsycoEval_CallObjectWithKeywords(po,
					PsycoTuple_GET_ITEM(vargs, 0),
					alist, kwdict);
		vinfo_xdecref(t, po);
		return retval;
	}

	if (PycException_Occurred(po))
		return NULL;
	return psyco_generic_call(po, cimpl_apply, CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vargs);
}

static vinfo_t* pbuiltin_divmod(PsycoObject* po, vinfo_t* vself, vinfo_t* vargs)
{
	int tuplesize = PsycoTuple_Load(vargs);  /* -1 if unknown */
	
	if (tuplesize == 2) {
		return PsycoNumber_Divmod(po,
					  PsycoTuple_GET_ITEM(vargs, 0),
					  PsycoTuple_GET_ITEM(vargs, 1));
	}
	return psyco_generic_call(po, cimpl_divmod, CfReturnRef|CfPyErrIfNull,
				  "lv", NULL, vargs);
}


/* Bound the amount of code generated for a constant-sized tuple. General
   iterables remain in CPython so iteration and callbacks occur exactly once. */
#define MAX_INLINE_ITEMS 8

static vinfo_t* pbuiltin_min_max(PsycoObject* po, vinfo_t* self, vinfo_t* args,
				 vinfo_t* kw, PyCFunction builtin, int op)
{
	vinfo_t* items = args;
	int i, n = PsycoTuple_Load(args);
	if (n == 1) {
		items = PsycoTuple_GET_ITEM(args, 0);
		n = Psyco_KnownType(items) == &PyTuple_Type ? PsycoTuple_Load(items) : -1;
	}
	if (n > 0 && n <= MAX_INLINE_ITEMS && psyco_knowntobe(kw, 0)) {
		vinfo_t* best = PsycoTuple_GET_ITEM(items, 0);
		/* Rich comparisons may call application code or start recursive
		   comparisons. Leave them in CPython; only inline exact ints. */
		for (i = 0; i < n; i++)
			if (Psyco_KnownType(PsycoTuple_GET_ITEM(items, i)) != &PyInt_Type)
				goto fallback;
		for (i = 1; i < n; i++) {
			vinfo_t* item = PsycoTuple_GET_ITEM(items, i);
			vinfo_t* a = PsycoInt_AS_LONG(po, item);
			vinfo_t* b = PsycoInt_AS_LONG(po, best);
			condition_code_t cc;
			if (!a || !b)
				return NULL;
			cc = integer_cmp(po, a, b, op);
			if (cc == CC_ERROR)
				return NULL;
			if (runtime_condition_f(po, cc))
				best = item;
		}
		vinfo_incref(best);
		return best;
	}
fallback:
	return psyco_generic_call(po, builtin, CfReturnRef|CfPyErrIfNull, "vvv", self, args, kw);
}

static vinfo_t* pbuiltin_min(PsycoObject* po, vinfo_t* self, vinfo_t* args, vinfo_t* kw)
{
	return pbuiltin_min_max(po, self, args, kw, cimpl_min, Py_LT);
}

static vinfo_t* pbuiltin_max(PsycoObject* po, vinfo_t* self, vinfo_t* args, vinfo_t* kw)
{
	return pbuiltin_min_max(po, self, args, kw, cimpl_max, Py_GT);
}

static vinfo_t* pbuiltin_sum(PsycoObject* po, vinfo_t* self, vinfo_t* args)
{
	int nargs = PsycoTuple_Load(args);
	if (nargs == 1 || nargs == 2) {
		vinfo_t* items = PsycoTuple_GET_ITEM(args, 0);
		vinfo_t* start = nargs == 2 ? PsycoTuple_GET_ITEM(args, 1) : NULL;
		int n = Psyco_KnownType(items) == &PyTuple_Type ? PsycoTuple_Load(items) : -1;
		if (n >= 0 && n <= MAX_INLINE_ITEMS &&
		    (!start || Psyco_KnownType(start) == &PyInt_Type)) {
			int i;
			vinfo_t* acc;
			if (start) {
				vinfo_incref(start);
				acc = start;
			}
			else
				acc = PsycoInt_FROM_LONG(psyco_vi_Zero());
			for (i = 0; i < n; i++) {
				vinfo_t* next = PsycoNumber_Add(po, acc, PsycoTuple_GET_ITEM(items, i));
				vinfo_decref(acc, po);
				if (!next)
					return NULL;
				acc = next;
			}
			return acc;
		}
	}
	return psyco_generic_call(po, cimpl_sum, CfReturnRef|CfPyErrIfNull, "vv", self, args);
}

static vinfo_t* pbuiltin_pow(PsycoObject* po, vinfo_t* self, vinfo_t* args)
{
	int n = PsycoTuple_Load(args);
	if (n == 2 || n == 3) {
		vinfo_t* mod = n == 2 ? psyco_vi_None() : PsycoTuple_GET_ITEM(args, 2);
		vinfo_t* result = PsycoNumber_Power(po, PsycoTuple_GET_ITEM(args, 0),
						   PsycoTuple_GET_ITEM(args, 1), mod);
		if (n == 2)
			vinfo_decref(mod, po);
		return result;
	}
	return psyco_generic_call(po, cimpl_pow, CfReturnRef|CfPyErrIfNull, "vv", self, args);
}

static vinfo_t* pbuiltin_iter(PsycoObject* po, vinfo_t* self, vinfo_t* args)
{
	if (PsycoTuple_Load(args) == 1)
		/* The result escapes to Python, which can inspect its concrete type. */
		return psyco_generic_call(po, PyObject_GetIter, CfReturnRef|CfPyErrIfNull,
					  "v", PsycoTuple_GET_ITEM(args, 0));
	return psyco_generic_call(po, cimpl_iter, CfReturnRef|CfPyErrIfNull, "vv", self, args);
}

/***************************************************************/


INITIALIZATIONFN
void psyco_bltinmodule_init(void)
{
	PyObject* md = Psyco_DefineMetaModule("__builtin__");

#define DEFMETA(name, flags)							\
    cimpl_ ## name = Psyco_DefineModuleFn(md, #name, flags, &pbuiltin_ ## name)

	DEFMETA( range,		METH_VARARGS );
	DEFMETA( chr,		METH_VARARGS );
	DEFMETA( ord,		METH_O );
	DEFMETA( id,		METH_O );
	DEFMETA( hash,		METH_O );
	DEFMETA( min,		METH_VARARGS|METH_KEYWORDS );
	DEFMETA( max,		METH_VARARGS|METH_KEYWORDS );
	DEFMETA( sum,		METH_VARARGS );
	DEFMETA( pow,		METH_VARARGS );
	DEFMETA( len,		METH_O );
	DEFMETA( abs,		METH_O );
	DEFMETA( apply,		METH_VARARGS );
	DEFMETA( divmod,	METH_VARARGS );
	DEFMETA( iter,		METH_VARARGS );
	cimpl_xrange = Psyco_DefineModuleC(md, "xrange", METH_VARARGS,
                                           &pbuiltin_xrange, prange_new);

	Psyco_DefineMeta(PyFloat_Type.tp_new, pnumber_new);
	Psyco_DefineMeta(PyInt_Type.tp_new, pnumber_new);

#undef DEFMETA
	Py_XDECREF(md);
}
