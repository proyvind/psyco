/* All kernels take and return the uncomplemented running remainder. */
typedef uint32_t (*CrcKernel)(uint32_t, const unsigned char *, size_t);
typedef struct {
    CrcKernel update;
    const char *name;
} CrcDispatch;

static uint32_t crc_tables[2][256];

static void init_crc_tables(void)
{
    const uint32_t polys[] = {0xedb88320u, 0x82f63b78u};
    for (unsigned k = 0; k < 2; k++) {
        for (unsigned i = 0; i < 256; i++) {
            uint32_t r = i;
            for (unsigned bit = 0; bit < 8; bit++)
                r = (r >> 1) ^ (polys[k] & (0u - (r & 1)));
            crc_tables[k][i] = r;
        }
    }
}

static uint32_t crc_table_update(const uint32_t *table, uint32_t r, const unsigned char *p, size_t n)
{
    while (n--)
        r = (r >> 8) ^ table[(r ^ *p++) & 255];
    return r;
}

static uint32_t crc_ieee(uint32_t r, const unsigned char *p, size_t n)
{
    return crc_table_update(crc_tables[0], r, p, n);
}

static uint32_t crc_castagnoli(uint32_t r, const unsigned char *p, size_t n)
{
    return crc_table_update(crc_tables[1], r, p, n);
}

static CrcDispatch ieee_small = {crc_ieee, "baseline"}, ieee_large = {crc_ieee, "baseline"};
static CrcDispatch castagnoli_small = {crc_castagnoli, "baseline"}, castagnoli_large = {crc_castagnoli, "baseline"};

static const CrcDispatch *crc_for(int use_castagnoli, size_t n)
{
    if (use_castagnoli)
        return n >= 512 ? &castagnoli_large : &castagnoli_small;
    return n >= 128 ? &ieee_large : &ieee_small;
}

#if defined(__x86_64__) || defined(__i386__)
static BYTE_TARGET("sse4.2") uint32_t crc_sse42(uint32_t r, const unsigned char *p, size_t n)
{
    while (n >= sizeof(unsigned long)) {
        unsigned long word;
        memcpy(&word, p, sizeof(word));
#ifdef __x86_64__
        r = (uint32_t)_mm_crc32_u64(r, word);
#else
        r = _mm_crc32_u32(r, word);
#endif
        p += sizeof(word);
        n -= sizeof(word);
    }
    while (n--)
        r = _mm_crc32_u8(r, *p++);
    return r;
}

static inline __attribute__((target("sse2,pclmul"))) __m128i
crc_fold(__m128i from, __m128i powers, __m128i into)
{
    __m128i lo = _mm_clmulepi64_si128(from, powers, 0x00);
    __m128i hi = _mm_clmulepi64_si128(from, powers, 0x11);
    return _mm_xor_si128(into, _mm_xor_si128(lo, hi));
}

/* Fold four streams across 64 bytes, then join them in byte order. For a
 * stride of s bits the reflected constants represent x^(s+32) and x^(s-32)
 * modulo the selected polynomial. Each residue is reflected in 32 bits
 * and shifted one bit left for PCLMUL's product in reflected bit order. */
typedef struct {
    uint64_t k544, k480, k160, k96, k64, generator, reciprocal;
} CrcPolynomial;

static BYTE_TARGET("sse2,pclmul") uint32_t
crc_fold_buffer(uint32_t r, const unsigned char *p, size_t n, const CrcPolynomial *poly, const uint32_t *table)
{
    if (n < 64)
        return crc_table_update(table, r, p, n);
    const __m128i by64 = _mm_set_epi64x(poly->k480, poly->k544);
    const __m128i by16 = _mm_set_epi64x(poly->k96, poly->k160);
    __m128i a = _mm_xor_si128(_mm_cvtsi32_si128((int)r), _mm_loadu_si128((const __m128i *)p));
    __m128i b = _mm_loadu_si128((const __m128i *)(p + 16));
    __m128i c = _mm_loadu_si128((const __m128i *)(p + 32));
    __m128i d = _mm_loadu_si128((const __m128i *)(p + 48));
    p += 64;
    n -= 64;
    while (n >= 64) {
        a = crc_fold(a, by64, _mm_loadu_si128((const __m128i *)p));
        b = crc_fold(b, by64, _mm_loadu_si128((const __m128i *)(p + 16)));
        c = crc_fold(c, by64, _mm_loadu_si128((const __m128i *)(p + 32)));
        d = crc_fold(d, by64, _mm_loadu_si128((const __m128i *)(p + 48)));
        p += 64;
        n -= 64;
    }
    a = crc_fold(crc_fold(crc_fold(a, by16, b), by16, c), by16, d);
    while (n >= 16) {
        a = crc_fold(a, by16, _mm_loadu_si128((const __m128i *)p));
        p += 16;
        n -= 16;
    }
    /* Fold 128 to 64 bits using the reflected x^96 and x^64 residues. */
    const __m128i low32 = _mm_cvtsi32_si128(-1);
    const __m128i k64 = _mm_set_epi64x(0, poly->k64);
    a = _mm_xor_si128(_mm_srli_si128(a, 8), _mm_clmulepi64_si128(a, by16, 0x10));
    a = _mm_xor_si128(_mm_srli_si128(a, 4), _mm_clmulepi64_si128(_mm_and_si128(a, low32), k64, 0));
    /* Barrett reduction. The low constant is the reflected reciprocal of
     * the generator and the high constant includes its leading bit. */
    const __m128i divisor = _mm_set_epi64x(poly->generator, poly->reciprocal);
    __m128i q = _mm_clmulepi64_si128(_mm_and_si128(a, low32), divisor, 0);
    a = _mm_xor_si128(a, _mm_clmulepi64_si128(_mm_and_si128(q, low32), divisor, 0x10));
    return crc_table_update(table, (uint32_t)_mm_cvtsi128_si32(_mm_srli_si128(a, 4)), p, n);
}

static uint32_t ieee_pclmul(uint32_t r, const unsigned char *p, size_t n)
{
    static const CrcPolynomial poly = {0x154442bd4, 0x1c6e41596, 0x1751997d0, 0xccaa009e,
                                       0x163cd6124, 0x1db710641, 0x1f7011641};
    return crc_fold_buffer(r, p, n, &poly, crc_tables[0]);
}

static uint32_t castagnoli_pclmul(uint32_t r, const unsigned char *p, size_t n)
{
    static const CrcPolynomial poly = {0x740eef02, 0x9e4addf8, 0xf20c0dfe, 0x14cd00bd6,
                                       0xdd45aab8, 0x105ec76f1, 0xdea713f1};
    return crc_fold_buffer(r, p, n, &poly, crc_tables[1]);
}
#elif defined(__aarch64__) && defined(HWCAP_CRC32)
#include <arm_acle.h>
static inline __attribute__((target("+crc"))) uint32_t
arm_crc_update(uint32_t r, const unsigned char *p, size_t n, int use_castagnoli)
{
    while (n >= 8) {
        uint64_t word;
        memcpy(&word, p, sizeof(word));
#if __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
        word = __builtin_bswap64(word);
#endif
        r = use_castagnoli ? __crc32cd(r, word) : __crc32d(r, word);
        p += 8;
        n -= 8;
    }
    while (n--) {
        unsigned char b = *p++;
        r = use_castagnoli ? __crc32cb(r, b) : __crc32b(r, b);
    }
    return r;
}

static BYTE_TARGET("+crc") uint32_t crc_arm_ieee(uint32_t r, const unsigned char *p, size_t n)
{
    return arm_crc_update(r, p, n, 0);
}

static BYTE_TARGET("+crc") uint32_t crc_arm_castagnoli(uint32_t r, const unsigned char *p, size_t n)
{
    return arm_crc_update(r, p, n, 1);
}
#endif
