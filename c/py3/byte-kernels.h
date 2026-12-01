/* All functions consume at most 4096 immutable bytes. ISA-specific entry
 * points stay out of baseline code, even when building a wheel with PGO. */
#include <pthread.h>

typedef unsigned (*ByteKernel)(const unsigned char *, size_t);
typedef struct {
    ByteKernel sum, bits, xor_bytes, squares;
    const char *sum_name, *bits_name, *xor_name, *squares_name;
} ByteKernels;

static unsigned sum_base(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    for (size_t i = 0; i < n; i++)
        sum += p[i];
    return sum;
}

static unsigned bits_base(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    for (size_t i = 0; i < n; i++) {
        unsigned b = p[i];
        b -= (b >> 1) & 0x55;
        b = (b & 0x33) + ((b >> 2) & 0x33);
        sum += (b + (b >> 4)) & 15;
    }
    return sum;
}

#define BYTE_TARGET(isa) __attribute__((target(isa), noinline))
#if defined(__i386__) || defined(__x86_64__)
#include <cpuid.h>
#include <immintrin.h>

static BYTE_TARGET("sse2") unsigned sum_sse2(const unsigned char *p, size_t n)
{
    __m128i sum = _mm_setzero_si128();
    while (n >= 16) {
        __m128i v = _mm_loadu_si128((const __m128i *)p);
        sum = _mm_add_epi64(sum, _mm_sad_epu8(v, _mm_setzero_si128()));
        p += 16;
        n -= 16;
    }
    uint64_t lanes[2];
    _mm_storeu_si128((__m128i *)lanes, sum);
    return (unsigned)(lanes[0] + lanes[1]) + sum_base(p, n);
}

static BYTE_TARGET("popcnt") unsigned bits_popcnt(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    while (n >= sizeof(unsigned long)) {
        unsigned long word;
        memcpy(&word, p, sizeof(word));
        sum += __builtin_popcountl(word);
        p += sizeof(word);
        n -= sizeof(word);
    }
    return sum + bits_base(p, n);
}

static BYTE_TARGET("avx2") unsigned sum_avx2(const unsigned char *p, size_t n)
{
    __m256i sum = _mm256_setzero_si256();
    while (n >= 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)p);
        sum = _mm256_add_epi64(sum, _mm256_sad_epu8(v, _mm256_setzero_si256()));
        p += 32;
        n -= 32;
    }
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i *)lanes, sum);
    unsigned total = (unsigned)(lanes[0] + lanes[1] + lanes[2] + lanes[3]);
    if (n) {
        /* GCC can sink VZEROUPPER past the legacy SSE tail in a PGO build. */
        _mm256_zeroupper();
        total += sum_sse2(p, n);
    }
    return total;
}

static BYTE_TARGET("avx2") unsigned bits_avx2(const unsigned char *p, size_t n)
{
    const __m128i table = _mm_setr_epi8(0,1,1,2,1,2,2,3,1,2,2,3,2,3,3,4);
    const __m256i lookup = _mm256_broadcastsi128_si256(table), mask = _mm256_set1_epi8(15);
    __m256i sum = _mm256_setzero_si256();
    while (n >= 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)p);
        __m256i lo = _mm256_shuffle_epi8(lookup, _mm256_and_si256(v, mask));
        __m256i hi = _mm256_shuffle_epi8(lookup, _mm256_and_si256(_mm256_srli_epi16(v, 4), mask));
        __m256i bits = _mm256_add_epi8(lo, hi);
        sum = _mm256_add_epi64(sum, _mm256_sad_epu8(bits, _mm256_setzero_si256()));
        p += 32;
        n -= 32;
    }
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i *)lanes, sum);
    return (unsigned)(lanes[0] + lanes[1] + lanes[2] + lanes[3]) + bits_base(p, n);
}

static BYTE_TARGET("avx512f,avx512bw") unsigned sum_avx512(const unsigned char *p, size_t n)
{
    __m512i sum = _mm512_setzero_si512();
    while (n >= 64) {
        __m512i v = _mm512_loadu_si512(p);
        sum = _mm512_add_epi64(sum, _mm512_sad_epu8(v, _mm512_setzero_si512()));
        p += 64;
        n -= 64;
    }
    return (unsigned)_mm512_reduce_add_epi64(sum) + (n ? sum_avx2(p, n) : 0);
}

#ifdef bit_AVX512VPOPCNTDQ
static BYTE_TARGET("avx512f,avx512vpopcntdq") unsigned bits_avx512(const unsigned char *p, size_t n)
{
    __m512i sum = _mm512_setzero_si512();
    while (n >= 64) {
        sum = _mm512_add_epi64(sum, _mm512_popcnt_epi64(_mm512_loadu_si512(p)));
        p += 64;
        n -= 64;
    }
    return (unsigned)_mm512_reduce_add_epi64(sum) + (n ? bits_avx2(p, n) : 0);
}
#endif

#elif defined(__aarch64__)
#include <sys/auxv.h>
#include <asm/hwcap.h>
#include <arm_neon.h>

static unsigned reduce_neon(const unsigned char *p, size_t n, int count_bits)
{
    uint32x4_t sum = vdupq_n_u32(0);
    while (n >= 16) {
        uint8x16_t v = vld1q_u8(p);
        if (count_bits)
            v = vcntq_u8(v);
        sum = vpadalq_u16(sum, vpaddlq_u8(v));
        p += 16;
        n -= 16;
    }
    return vaddvq_u32(sum) + (count_bits ? bits_base(p, n) : sum_base(p, n));
}

static unsigned sum_neon(const unsigned char *p, size_t n) { return reduce_neon(p, n, 0); }
static unsigned bits_neon(const unsigned char *p, size_t n) { return reduce_neon(p, n, 1); }

#if defined(__has_include)
#if __has_include(<arm_sve.h>) && defined(HWCAP_SVE)
#define PSYCO_HAVE_SVE 1
#include <arm_sve.h>
static BYTE_TARGET("+sve") unsigned sum_sve(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    for (size_t i = 0; i < n; i += svcntb()) {
        svbool_t active = svwhilelt_b8((uint64_t)i, (uint64_t)n);
        sum += (unsigned)svaddv_u8(active, svld1_u8(active, p + i));
    }
    return sum;
}

static BYTE_TARGET("+sve") unsigned bits_sve(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    for (size_t i = 0; i < n; i += svcntb()) {
        svbool_t active = svwhilelt_b8((uint64_t)i, (uint64_t)n);
        svuint8_t v = svcnt_u8_x(active, svld1_u8(active, p + i));
        sum += (unsigned)svaddv_u8(active, v);
    }
    return sum;
}

#ifdef HWCAP2_SVE2
static BYTE_TARGET("+sve2") unsigned bits_sve2(const unsigned char *p, size_t n)
{
    /* Even at VL=128 and the maximum 4096-byte chunk each halfword sums
     * at most 256 pairs of eight-bit counts, well below UINT16_MAX. */
    svuint16_t sum = svdup_u16(0);
    for (size_t i = 0; i < n; i += svcntb()) {
        svbool_t active = svwhilelt_b8((uint64_t)i, (uint64_t)n);
        svuint8_t bytes = svld1_u8(active, p + i);
        sum = svadalp_u16_m(svptrue_b16(), sum, svcnt_u8_x(svptrue_b8(), bytes));
    }
    return (unsigned)svaddv_u16(svptrue_b16(), sum);
}
#endif
#endif
#endif
#endif
