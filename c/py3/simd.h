/* Shared by the public-ABI adapter and the frame evaluator. Initialization
 * publishes a process-wide, read-only dispatch table to all interpreters. */
#include <limits.h>
#include "byte-kernels.h"
#include "cached-tuple.h"
#include "xor-kernels.h"
#include "square-kernels.h"
#include "crc-kernels.h"
#undef BYTE_TARGET

/* Index by input length. A narrower kernel can win on small inputs. */
static ByteKernels byte_kernels[4];
static pthread_once_t simd_once = PTHREAD_ONCE_INIT;
static const char *simd_features[16];
static unsigned simd_feature_count;
#if defined(__x86_64__) || defined(__i386__)
static int word_popcnt, word_lzcnt, word_bmi1, word_bmi2;
#ifdef __x86_64__
enum { X64_BASE_REGS = 6, X64_APX_REGS = 16 };
static int word_apx, word_apx_ndd;
#endif
#elif defined(__aarch64__)
static int word_asimd;
#endif

static unsigned byte_tier(size_t n)
{
    return n < 16 ? 0 : n < 128 ? 1 : n < 512 ? 2 : 3;
}

static void init_simd(void)
{
    init_crc_tables();
    const char *cap = Py_GETENV("PSYCO_SIMD_MAX_BITS");
#if defined(__i386__) || defined(__x86_64__) || defined(__aarch64__)
    const char *disable_word_isa = Py_GETENV("PSYCO_DISABLE_WORD_ISA");
    int use_word_isa = !disable_word_isa || strcmp(disable_word_isa, "1");
#endif
    unsigned limit = UINT_MAX;
    if (cap) {
        if (!strcmp(cap, "0")) limit = 0;
        else if (!strcmp(cap, "128")) limit = 128;
        else if (!strcmp(cap, "256")) limit = 256;
        else if (!strcmp(cap, "512")) limit = 512;
    }
    ByteKernels k = {sum_base, bits_base, xor_base, squares_base, "baseline", "baseline", "baseline", "baseline"};
    for (unsigned i = 0; i < 4; i++)
        byte_kernels[i] = k;
#if defined(__i386__) || defined(__x86_64__)
    unsigned a, b, c, d;
    if (!__get_cpuid(1, &a, &b, &c, &d))
        return;
    if (c & bit_SSE4_2) {
        simd_features[simd_feature_count++] = "sse4.2";
        if (use_word_isa)
            castagnoli_small = castagnoli_large = (CrcDispatch){crc_sse42, "sse4.2"};
    }
    if (c & bit_POPCNT) {
        simd_features[simd_feature_count++] = "popcnt";
        word_popcnt = use_word_isa;
        k.bits = bits_popcnt;
        k.bits_name = "popcnt";
    }
    if ((d & bit_SSE2) && (d & bit_FXSAVE)) {
        simd_features[simd_feature_count++] = "sse2";
        if (c & bit_PCLMUL) {
            simd_features[simd_feature_count++] = "pclmulqdq";
            if (limit >= 128) {
                ieee_large = (CrcDispatch){ieee_pclmul, "pclmulqdq"};
                castagnoli_large = (CrcDispatch){castagnoli_pclmul, "pclmulqdq"};
            }
        }
        if (limit >= 128) {
            k.sum = sum_sse2;
            k.sum_name = k.xor_name = "sse2";
            k.xor_bytes = xor_sse2;
        }
    }
    byte_kernels[1] = byte_kernels[2] = byte_kernels[3] = k;
    unsigned ext_a, ext_b, ext_c, ext_d;
    if (__get_cpuid(0x80000001u, &ext_a, &ext_b, &ext_c, &ext_d) && (ext_c & bit_LZCNT)) {
        word_lzcnt = use_word_isa;
        simd_features[simd_feature_count++] = "lzcnt";
    }
    if (!__get_cpuid_count(7, 0, &a, &b, &ext_c, &d))
        return;
    if (b & bit_BMI) {
        word_bmi1 = use_word_isa;
        simd_features[simd_feature_count++] = "bmi1";
    }
    if (b & bit_BMI2) {
        word_bmi2 = use_word_isa;
        simd_features[simd_feature_count++] = "bmi2";
    }
    if ((c & (bit_XSAVE | bit_OSXSAVE)) != (bit_XSAVE | bit_OSXSAVE))
        return;
    unsigned xcr0, high;
    __asm__ ("xgetbv" : "=a"(xcr0), "=d"(high) : "c"(0));
#ifdef __x86_64__
    /* Leaf 7.0:EAX bounds its subleaves. EGPR state is independent of AVX. */
    unsigned apx_a, apx_b, apx_c, apx_d;
    if (a >= 1 && (xcr0 & (1u << 19)) &&
        __get_cpuid_count(7, 1, &apx_a, &apx_b, &apx_c, &apx_d) && (apx_d & (1u << 21))) {
        simd_features[simd_feature_count++] = "apx_f";
        word_apx = use_word_isa;
        if (__get_cpuid_count(0x29, 0, &apx_a, &apx_b, &apx_c, &apx_d) && (apx_b & 1)) {
            simd_features[simd_feature_count++] = "apx_nci_ndd_nf";
            word_apx_ndd = use_word_isa;
        }
    }
#endif
    if (!(c & bit_AVX) || (xcr0 & 6) != 6 || !(b & bit_AVX2))
        return;
    simd_features[simd_feature_count++] = "avx2";
    if (limit >= 256)
        k = (ByteKernels){sum_avx2, bits_avx2, xor_avx2, squares_avx2, "avx2", "avx2", "avx2", "avx2"};
#ifdef PSYCO_CACHED_TUPLE
    if (limit >= 256 && !(sizeof(PyLongObject) & SMALL_ALIGN_MASK)) {
        cached_tuple_kernel = tuple_avx2;
        cached_tuple_name = "avx2";
    }
#endif
    byte_kernels[2] = byte_kernels[3] = k;
    /* XMM, YMM, opmask, ZMM_Hi256 and Hi16_ZMM must all be saved by the OS. */
    if ((xcr0 & 0xe6) != 0xe6)
        return;
    const char *dot_isa = avx10_dot_isa(a);
    if (dot_isa) {
        simd_features[simd_feature_count++] = dot_isa;
        if (limit >= 512) {
            k.squares = squares_avx10;
            k.squares_name = dot_isa;
            byte_kernels[3] = k;
        }
    }
    if (!(b & bit_AVX512F))
        return;
    simd_features[simd_feature_count++] = "avx512f";
#ifdef PSYCO_CACHED_TUPLE
    if (limit >= 512 && !(sizeof(PyLongObject) & SMALL_ALIGN_MASK)) {
        cached_tuple_kernel = tuple_avx512;
        cached_tuple_name = "avx512f";
    }
#endif
    if (limit >= 512) {
        k.xor_bytes = xor_avx512;
        k.xor_name = "avx512f";
    }
    if (b & bit_AVX512BW) {
        simd_features[simd_feature_count++] = "avx512bw";
        if (limit >= 512) {
            k.sum = sum_avx512;
            k.sum_name = "avx512bw";
        }
    }
#ifdef bit_AVX512VPOPCNTDQ
    if (ext_c & bit_AVX512VPOPCNTDQ) {
        simd_features[simd_feature_count++] = "avx512vpopcntdq";
        if (limit >= 512) {
            k.bits = bits_avx512;
            k.bits_name = "avx512vpopcntdq";
        }
    }
#endif
    byte_kernels[3] = k;
#elif defined(__aarch64__)
    unsigned long hw = getauxval(AT_HWCAP);
#ifdef HWCAP_CRC32
    if (hw & HWCAP_CRC32) {
        simd_features[simd_feature_count++] = "arm-crc32";
        if (use_word_isa) {
            ieee_small = ieee_large = (CrcDispatch){crc_arm_ieee, "arm-crc32"};
            castagnoli_small = castagnoli_large = (CrcDispatch){crc_arm_castagnoli, "arm-crc32"};
        }
    }
#endif
    if (hw & HWCAP_ASIMD) {
        word_asimd = use_word_isa && limit >= 128;
        simd_features[simd_feature_count++] = "asimd";
#ifdef PSYCO_CACHED_TUPLE
        if (limit >= 128 && !(sizeof(PyLongObject) & SMALL_ALIGN_MASK)) {
            cached_tuple_kernel = tuple_neon;
            cached_tuple_name = "asimd";
        }
#endif
        if (limit >= 128)
            k = (ByteKernels){sum_neon, bits_neon, xor_neon, squares_base, "asimd", "asimd", "asimd", "baseline"};
    }
    byte_kernels[1] = byte_kernels[2] = byte_kernels[3] = k;
#ifdef PSYCO_HAVE_SVE
    if (hw & HWCAP_SVE) {
        simd_features[simd_feature_count++] = "sve";
        /* SVE's vector length is per-thread and can change after import. */
        if (limit == UINT_MAX)
            byte_kernels[3] = (ByteKernels){sum_sve, bits_sve, xor_sve, squares_sve, "sve", "sve", "sve", "sve"};
#ifdef HWCAP2_SVE2
        if (getauxval(AT_HWCAP2) & HWCAP2_SVE2) {
            simd_features[simd_feature_count++] = "sve2";
            if (limit == UINT_MAX) {
                byte_kernels[3].bits = bits_sve2;
                byte_kernels[3].bits_name = "sve2";
            }
        }
#endif
    }
#endif
#else
    (void)limit;
#endif
}

static PyObject *simd_info(PyObject *module, PyObject *args)
{
    Py_ssize_t length = 4096;
    if (!PyArg_ParseTuple(args, "|n:cpu_features", &length))
        return NULL;
    if (length < 0) {
        PyErr_SetString(PyExc_ValueError, "length must be nonnegative");
        return NULL;
    }
    PyObject *features = PyTuple_New(simd_feature_count);
    if (!features)
        return NULL;
    for (unsigned i = 0; i < simd_feature_count; i++) {
        PyObject *name = PyUnicode_FromString(simd_features[i]);
        if (!name) {
            Py_DECREF(features);
            return NULL;
        }
        PyTuple_SET_ITEM(features, i, name);
    }
    const ByteKernels *k = &byte_kernels[byte_tier((size_t)length)];
    const char *tuple_isa = "baseline";
#ifdef PSYCO_CACHED_TUPLE
    if (length >= 32)
        tuple_isa = cached_tuple_name;
#endif
    const char *count = "baseline", *length_isa = "baseline", *mask = "baseline", *shift = "baseline";
#if defined(__x86_64__) || defined(__i386__)
    if (word_popcnt) count = "popcnt";
    if (word_lzcnt) length_isa = "lzcnt";
#ifdef __x86_64__
    if (word_bmi1) mask = "bmi1";
    if (word_bmi2) shift = "bmi2";
#endif
#elif defined(__aarch64__)
    if (word_asimd) count = "asimd";
    length_isa = "clz";
#endif
    int scalar_regs = 0, scalar_ndd = 0;
#if defined(PSYCO_SCALAR_ENTRY) && defined(__x86_64__)
    scalar_regs = word_apx ? X64_APX_REGS : X64_BASE_REGS;
    scalar_ndd = word_apx_ndd;
#elif defined(PSYCO_SCALAR_ENTRY) && defined(__aarch64__)
    scalar_regs = 4;
#endif
    return Py_BuildValue("{s:s,s:N,s:s,s:s,s:s,s:s,s:s,s:s,s:s,s:s,s:i,s:O,s:s,s:s,s:s}",
                         "processor", PSYCO_CPU, "features", features,
                         "byte_sum", k->sum_name, "byte_bit_count", k->bits_name, "byte_xor", k->xor_name,
                         "small_int_tuple", tuple_isa, "int_bit_count", count, "int_bit_length", length_isa,
                         "low_bit_mask", mask, "variable_shift", shift, "scalar_int_registers", scalar_regs,
                         "scalar_int_ndd", scalar_ndd ? Py_True : Py_False, "byte_sum_squares", k->squares_name,
                         "crc32", crc_for(0, (size_t)length)->name, "crc32c", crc_for(1, (size_t)length)->name);
}
