/* XOR is associative on bytes. Fold lanes once per chunk, then handle the
 * tail with bounded loads. Byte order does not affect the final parity. */
static unsigned fold_xor_word(uint64_t word)
{
    word ^= word >> 32;
    word ^= word >> 16;
    return (unsigned)(word ^ (word >> 8)) & 255;
}

static unsigned xor_base(const unsigned char *p, size_t n)
{
    uint64_t word = 0;
    while (n >= sizeof(word)) {
        uint64_t next;
        memcpy(&next, p, sizeof(next));
        word ^= next;
        p += sizeof(next);
        n -= sizeof(next);
    }
    unsigned tail = fold_xor_word(word);
    for (size_t i = 0; i < n; i++)
        tail ^= p[i];
    return tail;
}

#if defined(__i386__) || defined(__x86_64__)
static BYTE_TARGET("sse2") unsigned xor_sse2(const unsigned char *p, size_t n)
{
    __m128i v = _mm_setzero_si128();
    while (n >= 16) {
        v = _mm_xor_si128(v, _mm_loadu_si128((const __m128i *)p));
        p += 16;
        n -= 16;
    }
    uint64_t lanes[2];
    _mm_storeu_si128((__m128i *)lanes, v);
    return fold_xor_word(lanes[0] ^ lanes[1]) ^ xor_base(p, n);
}

static BYTE_TARGET("avx2") unsigned xor_avx2(const unsigned char *p, size_t n)
{
    __m256i v = _mm256_setzero_si256();
    while (n >= 32) {
        v = _mm256_xor_si256(v, _mm256_loadu_si256((const __m256i *)p));
        p += 32;
        n -= 32;
    }
    uint64_t lanes[4];
    _mm256_storeu_si256((__m256i *)lanes, v);
    return fold_xor_word(lanes[0] ^ lanes[1] ^ lanes[2] ^ lanes[3]) ^ xor_base(p, n);
}

static BYTE_TARGET("avx512f") unsigned xor_avx512(const unsigned char *p, size_t n)
{
    __m512i v = _mm512_setzero_si512();
    while (n >= 64) {
        v = _mm512_xor_si512(v, _mm512_loadu_si512(p));
        p += 64;
        n -= 64;
    }
    uint64_t lanes[8];
    _mm512_storeu_si512(lanes, v);
    return fold_xor_word(lanes[0] ^ lanes[1] ^ lanes[2] ^ lanes[3] ^
                         lanes[4] ^ lanes[5] ^ lanes[6] ^ lanes[7]) ^ xor_base(p, n);
}
#elif defined(__aarch64__)
static unsigned xor_neon(const unsigned char *p, size_t n)
{
    uint64x2_t v = vdupq_n_u64(0);
    while (n >= 16) {
        v = veorq_u64(v, vreinterpretq_u64_u8(vld1q_u8(p)));
        p += 16;
        n -= 16;
    }
    return fold_xor_word(vgetq_lane_u64(v, 0) ^ vgetq_lane_u64(v, 1)) ^ xor_base(p, n);
}
#ifdef PSYCO_HAVE_SVE
static BYTE_TARGET("+sve") unsigned xor_sve(const unsigned char *p, size_t n)
{
    svuint8_t v = svdup_u8(0);
    for (size_t i = 0; i < n; i += svcntb()) {
        svbool_t active = svwhilelt_b8((uint64_t)i, (uint64_t)n);
        v = sveor_u8_m(active, v, svld1_u8(active, p + i));
    }
    return sveorv_u8(svptrue_b8(), v);
}
#endif
#endif
