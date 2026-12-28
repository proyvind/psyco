#include <Python.h>
#include <immintrin.h>
#include <string.h>
#include <stdint.h>

// Private experiment for exact ASCII strings, default json.dumps only.
#define BYTE_TARGET(isa) __attribute__((target(isa), noinline))
enum { MAX_HITS = 64 };
typedef struct { Py_ssize_t at[MAX_HITS]; int count; } Hits;

static inline int remember(Hits *h, Py_ssize_t pos, uint64_t mask) {
    if (__builtin_popcountll(mask)>MAX_HITS-h->count) return 0;
    while (mask) {

        h->at[h->count++] = pos + __builtin_ctzll(mask);
        mask &= mask - 1;
    }
    return 1;
}

static BYTE_TARGET("avx2") int scan256(const char *s, Py_ssize_t n, Hits *h) {
    Py_ssize_t i=0;
    for (; i<=n-32; i+=32) {
        __m256i x=_mm256_loadu_si256((const __m256i *)(s+i));
        __m256i lo=_mm256_cmpgt_epi8(_mm256_set1_epi8(32),x);
        __m256i hi=_mm256_cmpeq_epi8(x,_mm256_set1_epi8(127));
        __m256i q=_mm256_cmpeq_epi8(x,_mm256_set1_epi8('"'));
        __m256i b=_mm256_cmpeq_epi8(x,_mm256_set1_epi8('\\'));
        unsigned mask=_mm256_movemask_epi8(_mm256_or_si256(
            _mm256_or_si256(lo,hi),_mm256_or_si256(q,b)));
        if (mask && !remember(h,i,mask)) return 0;
    }
    for (;i<n;i++)
        if ((s[i]<32 || s[i]==127 || s[i]=='"' || s[i]=='\\') &&
            !remember(h,i,1)) return 0;
    return 1;
}

static BYTE_TARGET("avx512f,avx512bw") int scan512(const char *s, Py_ssize_t n, Hits *h) {
    Py_ssize_t i=0;
    for (;i<=n-64;i+=64) {
        __m512i x=_mm512_loadu_si512(s+i);
        uint64_t mask=_mm512_cmplt_epi8_mask(x,_mm512_set1_epi8(32)) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8(127)) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8(34)) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8(92));
        if (mask && !remember(h,i,mask)) return 0;
    }
    if (i<n) {
        __mmask64 valid=(UINT64_C(1)<<(n-i))-1;
        __m512i x=_mm512_maskz_loadu_epi8(valid,s+i);
        uint64_t mask=valid & (_mm512_cmplt_epi8_mask(x,_mm512_set1_epi8(32)) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8(127)) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8('"')) |
            _mm512_cmpeq_epi8_mask(x,_mm512_set1_epi8('\\')));
        if (mask && !remember(h,i,mask)) return 0;
    }
    return 1;
}

static char short_escape(unsigned char c) {
    switch(c) {
        case '"': case '\\': return c;
        case '\b': return 'b';
        case '\f': return 'f';
        case '\n': return 'n';
        case '\r': return 'r';
        case '\t': return 't';
        default: return 0;
    }
}

// Called only for compact ASCII after the sparse offset array fills up.
static PyObject *dense(const char *s, Py_ssize_t n) {
    static const unsigned char extra[128] = {
        5,5,5,5,5,5,5,5,1,1,1,5,1,1,5,5,
        5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,5,
        [34]=1, [92]=1, [127]=5
    };
    static const char hex[]="0123456789abcdef";
    if (n>(PY_SSIZE_T_MAX-2)/6) Py_RETURN_NONE;
    Py_ssize_t len=n+2;
    for (Py_ssize_t i=0;i<n;i++) len+=extra[(unsigned char)s[i]];
    PyObject *out=PyUnicode_New(len,127);
    if (!out) return NULL;
    char *p=PyUnicode_DATA(out);
    *p++='"';
    for (Py_ssize_t i=0;i<n;i++) {
        unsigned char c=s[i];
        unsigned char size=extra[c];
        if (!size) { *p++=c; continue; }
        *p++=92;
        if (size==1) *p++=short_escape(c);
        else {
            memcpy(p,"u00",3);
            p+=3;
            *p++=hex[c>>4];
            *p++=hex[c&15];
        }
    }
    *p='"';
    return out;
}

static PyObject *quote(PyObject *module, PyObject *x) {
    if (!PyUnicode_CheckExact(x) || !PyUnicode_IS_COMPACT_ASCII(x)) Py_RETURN_NONE;
    Py_ssize_t n=PyUnicode_GET_LENGTH(x);
    if (n<256 || n>PY_SSIZE_T_MAX-2-5*MAX_HITS) Py_RETURN_NONE;
    const char *s=PyUnicode_DATA(x);
    Hits h;
    h.count=0;
    if (module==Py_True && __builtin_cpu_supports("avx512bw") &&
        __builtin_cpu_supports("avx512f")) {
        if (!scan512(s,n,&h)) return dense(s,n);
    } else {
        if (!__builtin_cpu_supports("avx2")) Py_RETURN_NONE;
        if (!scan256(s,n,&h)) return dense(s,n);
    }
    if (!h.count) {
        PyObject *plain=PyUnicode_New(n+2,127);
        if (!plain) return NULL;
        char *dst=PyUnicode_DATA(plain);
        dst[0]=dst[n+1]='"';
        memcpy(dst+1,s,n);
        return plain;
    }
    Py_ssize_t len=n+2;
    for (int i=0;i<h.count;i++) len+=short_escape(s[h.at[i]]) ? 1 : 5;
    PyObject *out=PyUnicode_New(len,127);
    if (!out) return NULL;
    char *p=PyUnicode_DATA(out);
    *p++='"';
    Py_ssize_t prev=0;
    for (int i=0;i<h.count;i++) {
        Py_ssize_t pos=h.at[i];
        memcpy(p,s+prev,pos-prev);
        p+=pos-prev;
        unsigned char c=s[pos];
        char e=short_escape(c);
        *p++='\\';
        if (e) *p++=e;
        else {
            static const char hex[]="0123456789abcdef";
            memcpy(p,"u00",3);
            p+=3;
            *p++=hex[c>>4];
            *p++=hex[c&15];
        }
        prev=pos+1;
    }
    memcpy(p,s+prev,n-prev);
    p[n-prev]='"';
    return out;
}
#if PY_VERSION_HEX >= 0x030E0000 && !defined(Py_GIL_DISABLED)
typedef struct {char data[8192]; size_t used; PyObject *isa;} Buffer;
static int put(Buffer *b,const char *s,size_t n) {
    if (n>sizeof b->data-b->used) return 0;
    memcpy(b->data+b->used,s,n);
    b->used+=n;
    return 1;
}
static int emit(Buffer *b,PyObject *x,int depth) {
    if (x==Py_True) return put(b,"true",4);
    if (x==Py_False) return put(b,"false",5);
    if (x==Py_None) return put(b,"null",4);
    if (PyLong_CheckExact(x)) {
        int overflow;
        long v=PyLong_AsLongAndOverflow(x,&overflow);
        if (overflow) return 0;
        unsigned long u=v<0 ? 0UL-(unsigned long)v : (unsigned long)v;
        char digits[32],*p=digits+sizeof digits;
        do { *--p='0'+u%10; u/=10; } while(u);
        if (v<0) *--p='-';
        return put(b,p,digits+sizeof digits-p);
    }
    if (PyFloat_CheckExact(x)) {
        double d=PyFloat_AS_DOUBLE(x);
        if (!Py_IS_FINITE(d)) return 0;
        char *s=PyOS_double_to_string(d,'r',0,Py_DTSF_ADD_DOT_0,NULL);
        if (!s) {PyErr_NoMemory(); return 0;}
        int ok=put(b,s,strlen(s));
        PyMem_Free(s);
        return ok;
    }
    if (PyUnicode_CheckExact(x) && PyUnicode_IS_COMPACT_ASCII(x)) {
        Py_ssize_t n=PyUnicode_GET_LENGTH(x);
        if ((size_t)n+2>sizeof b->data-b->used) return 0;
        if (n>=256) {
            PyObject *q=quote(b->isa,x);
            if (!q) return 0;
            int ok=q!=Py_None && put(b,PyUnicode_DATA(q),PyUnicode_GET_LENGTH(q));
            Py_DECREF(q);
            return ok;
        }
        const unsigned char *s=PyUnicode_DATA(x);
        for (Py_ssize_t i=0;i<n;i++)
            if (s[i]<32 || s[i]==127 || s[i]=='"' || s[i]==92) return 0;
        return put(b,"\"",1) && put(b,(const char*)s,n) && put(b,"\"",1);
    }
    if (!depth) return 0;
    if (PyList_CheckExact(x)) {
        if (PyList_GET_SIZE(x)>1024) return 0;
        if (!put(b,"[",1)) return 0;
        for (Py_ssize_t i=0;i<PyList_GET_SIZE(x);i++) {
            if (i && !put(b,", ",2)) return 0;
            if (!emit(b,PyList_GET_ITEM(x,i),depth-1)) return 0;
        }
        return put(b,"]",1);
    }
    if (PyDict_CheckExact(x)) {
        if (PyDict_GET_SIZE(x)>256) return 0;
        Py_ssize_t pos=0;
        int first=1;
        PyObject *key,*value;
        if (!put(b,"{",1)) return 0;
        while (PyDict_Next(x,&pos,&key,&value)) {
            if (!first && !put(b,", ",2)) return 0;
            first=0;
            if (!PyUnicode_CheckExact(key) || !emit(b,key,0) ||
                !put(b,": ",2) || !emit(b,value,depth-1)) return 0;
        }
        return put(b,"}",1);
    }
    return 0;
}
static __attribute__((noinline)) PyObject *container(PyObject *isa,PyObject *x) {
    Buffer b;
    b.used=0;
    b.isa=isa;
    if (emit(&b,x,4)) return PyUnicode_FromStringAndSize(b.data,b.used);
    if (PyErr_Occurred()) return NULL;
    Py_RETURN_NONE;
}
#endif
static PyObject *dispatch(PyObject *state, PyObject *const *args, Py_ssize_t n, PyObject *kw) {
    if (n==1 && !kw && PyUnicode_CheckExact(args[0])) {
        if (!PyUnicode_IS_COMPACT_ASCII(args[0]) && PyTuple_GET_SIZE(state)==3)
            return PyObject_CallOneArg(PyTuple_GET_ITEM(state,2),args[0]);
        PyObject *result=quote(PyTuple_GET_ITEM(state,1),args[0]);
        if (result!=Py_None) return result;
        Py_DECREF(result);
    }
#if PY_VERSION_HEX >= 0x030E0000 && !defined(Py_GIL_DISABLED)
    if (n==1 && !kw && (PyDict_CheckExact(args[0]) || PyList_CheckExact(args[0]))) {
        PyObject *r=container(PyTuple_GET_ITEM(state,1),args[0]);
        if (r!=Py_None) return r;
        Py_DECREF(r);
    }
#endif
    return PyObject_Vectorcall(PyTuple_GET_ITEM(state,0),args,n,kw);
}
static PyMethodDef fast={"dumps",_PyCFunction_CAST(dispatch),METH_FASTCALL|METH_KEYWORDS,NULL};
static PyObject *bind(PyObject *m, PyObject *fallback) {
    if (!PyTuple_CheckExact(fallback) || (PyTuple_GET_SIZE(fallback)!=2 && PyTuple_GET_SIZE(fallback)!=3) || !PyCallable_Check(PyTuple_GET_ITEM(fallback,0))) { PyErr_SetString(PyExc_TypeError,"expected (callable, use512[, unicode_encoder])"); return NULL; }
    return PyCFunction_New(&fast,fallback);
}
static PyMethodDef methods[]={{"bind",bind,METH_O,NULL},{"quote",quote,METH_O,NULL},{NULL}};
static struct PyModuleDef def={PyModuleDef_HEAD_INIT,"_sparse",NULL,-1,methods};
PyMODINIT_FUNC PyInit__sparse(void){return PyModule_Create(&def);}
