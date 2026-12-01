/* The caller supplies up to 4096 bytes. Even the horizontal sum of all
 * 255*255 terms fits in a signed dword. */
static unsigned squares_base(const unsigned char *p, size_t n)
{
    unsigned sum = 0;
    for (size_t i = 0; i < n; i++)
        sum += (unsigned)p[i] * p[i];
    return sum;
}

#if defined(__i386__) || defined(__x86_64__)
static BYTE_TARGET("avx2") unsigned squares_avx2(const unsigned char *p, size_t n)
{
    __m256i sum = _mm256_setzero_si256(), zero = _mm256_setzero_si256();
    while (n >= 32) {
        __m256i bytes = _mm256_loadu_si256((const __m256i *)p);
        __m256i lo = _mm256_unpacklo_epi8(bytes, zero);
        __m256i hi = _mm256_unpackhi_epi8(bytes, zero);
        __m256i pairs = _mm256_add_epi32(_mm256_madd_epi16(lo, lo), _mm256_madd_epi16(hi, hi));
        sum = _mm256_add_epi32(sum, pairs);
        p += 32;
        n -= 32;
    }
    __m128i half = _mm_add_epi32(_mm256_castsi256_si128(sum), _mm256_extracti128_si256(sum, 1));
    half = _mm_add_epi32(half, _mm_srli_si128(half, 8));
    half = _mm_add_epi32(half, _mm_srli_si128(half, 4));
    return (unsigned)_mm_cvtsi128_si32(half) + squares_base(p, n);
}

static BYTE_TARGET("avx512f") unsigned squares_avx10(const unsigned char *p, size_t n)
{
    __m512i sum = _mm512_setzero_si512();
    while (n >= 64) {
        /* EVEX.512 VPDPBUUD zmm0,zmm1,zmm1 (Intel order). Fixed operands
         * let baseline wheel toolchains assemble this without AVX10 headers. */
        register __m512i acc __asm__("zmm0") = sum;
        register __m512i bytes __asm__("zmm1") = _mm512_loadu_si512(p);
        __asm__(".byte 0x62,0xf2,0x74,0x48,0x50,0xc1" : "+v"(acc) : "v"(bytes));
        sum = acc;
        p += 64;
        n -= 64;
    }
    return (unsigned)_mm512_reduce_add_epi32(sum) + (n ? squares_avx2(p, n) : 0);
}

/* Called only after checking OS-enabled ZMM state. Leaf 24h.1:ECX[2]
 * also enumerates this instruction on AVX10.1 implementations. */
static const char *avx10_dot_isa(unsigned max_subleaf7)
{
    unsigned a, b, c, d;
    if (!max_subleaf7 || !__get_cpuid_count(7, 1, &a, &b, &c, &d) || !(d & (1u << 19)) ||
        !__get_cpuid_count(0x24, 0, &a, &b, &c, &d) || !(b & (1u << 18)))
        return NULL;
    unsigned version = b & 255;
    if (version >= 2)
        return "avx10.2";
    if (version == 1 && a >= 1 && __get_cpuid_count(0x24, 1, &a, &b, &c, &d) && (c & 4))
        return "avx10.1-v1-aux";
    return NULL;
}
#elif defined(PSYCO_HAVE_SVE)
static BYTE_TARGET("+sve") unsigned squares_sve(const unsigned char *p, size_t n)
{
    svuint32_t sum = svdup_u32(0);
    for (size_t i = 0; i < n; i += svcntb()) {
        svuint8_t bytes = svld1_u8(svwhilelt_b8((uint64_t)i, (uint64_t)n), p + i);
        sum = svdot_u32(sum, bytes, bytes);
    }
    return (unsigned)svaddv_u32(svptrue_b32(), sum);
}
#endif
