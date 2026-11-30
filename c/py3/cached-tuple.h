/* The pinned frame ABI stores immortal consecutive small ints in one array.
 * Validate pointers as integers. Never gather from an unvalidated object.
 * Callers supply a nonempty multiple of eight pointers, at most 512. */
#if defined(PSYCO_SCALAR_ENTRY) && (defined(__x86_64__) || defined(__aarch64__))
#include "internal/pycore_long.h"
#define PSYCO_CACHED_TUPLE 1
#define SMALL_LAST_OFFSET ((uint64_t)(_PY_NSMALLPOSINTS + _PY_NSMALLNEGINTS - 1) * sizeof(PyLongObject))
#define SMALL_ALIGN_MASK (sizeof(PyLongObject) - 1)
typedef int (*TupleKernel)(PyObject *const *, size_t, uintptr_t, int64_t *);

static int finish_tuple_sum(uint64_t offsets, size_t n, int64_t *result)
{
    *result = (int64_t)(offsets / sizeof(PyLongObject)) - (int64_t)n * _PY_NSMALLNEGINTS;
    return 1;
}

#ifdef __x86_64__
static BYTE_TARGET("avx2") int tuple_avx2(PyObject *const *items, size_t n, uintptr_t base, int64_t *result)
{
    __m256i start = _mm256_set1_epi64x(base), sum = _mm256_setzero_si256(), bad = sum;
    __m256i sign = _mm256_set1_epi64x(INT64_MIN);
    __m256i limit = _mm256_set1_epi64x(SMALL_LAST_OFFSET ^ (uint64_t)INT64_MIN);
    for (size_t i = 0; i < n; i += 4) {
        __m256i delta = _mm256_sub_epi64(_mm256_loadu_si256((const __m256i *)(items + i)), start);
        __m256i outside = _mm256_cmpgt_epi64(_mm256_xor_si256(delta, sign), limit);
        bad = _mm256_or_si256(bad, _mm256_or_si256(outside,
                               _mm256_and_si256(delta, _mm256_set1_epi64x(SMALL_ALIGN_MASK))));
        sum = _mm256_add_epi64(sum, delta);
    }
    if (!_mm256_testz_si256(bad, bad))
        return 0;
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i *)lanes, sum);
    return finish_tuple_sum(lanes[0] + lanes[1] + lanes[2] + lanes[3], n, result);
}

static BYTE_TARGET("avx512f") int tuple_avx512(PyObject *const *items, size_t n, uintptr_t base, int64_t *result)
{
    __m512i start = _mm512_set1_epi64(base), sum = _mm512_setzero_si512();
    __m512i limit = _mm512_set1_epi64(SMALL_LAST_OFFSET), align = _mm512_set1_epi64(SMALL_ALIGN_MASK);
    __mmask8 bad = 0;
    for (size_t i = 0; i < n; i += 8) {
        __m512i delta = _mm512_sub_epi64(_mm512_loadu_si512(items + i), start);
        bad |= _mm512_cmp_epu64_mask(delta, limit, _MM_CMPINT_GT) | _mm512_test_epi64_mask(delta, align);
        sum = _mm512_add_epi64(sum, delta);
    }
    return !bad && finish_tuple_sum((uint64_t)_mm512_reduce_add_epi64(sum), n, result);
}
#else
static int tuple_neon(PyObject *const *items, size_t n, uintptr_t base, int64_t *result)
{
    uint64x2_t start = vdupq_n_u64(base), sum = vdupq_n_u64(0), bad = sum;
    for (size_t i = 0; i < n; i += 2) {
        uint64x2_t v;
        memcpy(&v, items + i, sizeof(v));
        uint64x2_t delta = vsubq_u64(v, start);
        bad = vorrq_u64(bad, vorrq_u64(vcgtq_u64(delta, vdupq_n_u64(SMALL_LAST_OFFSET)),
                                       vandq_u64(delta, vdupq_n_u64(SMALL_ALIGN_MASK))));
        sum = vaddq_u64(sum, delta);
    }
    return !(vgetq_lane_u64(bad, 0) | vgetq_lane_u64(bad, 1))
           && finish_tuple_sum(vaddvq_u64(sum), n, result);
}
#endif
static TupleKernel cached_tuple_kernel;
static const char *cached_tuple_name = "baseline";
#endif
