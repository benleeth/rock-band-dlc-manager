#include "rb_crypto_internal.h"

#include <immintrin.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if (!defined(__x86_64__) && !defined(_M_X64)) || !defined(__AVX2__)
#error "This implementation requires x86-64 with AVX2."
#endif

#if defined(_MSC_VER) && !defined(__clang__)
typedef __m256i rb_unaligned_m256i;
#else
typedef __m256i_u rb_unaligned_m256i;
#endif

#define LANES 8
#define BATCH_SIZE (RB_CRYPTO_BLOCK_SIZE * LANES)

#define ROTATE_LEFT32(value, bits) \
    _mm256_or_si256( \
        _mm256_slli_epi32((value), (bits)), \
        _mm256_srli_epi32((value), 32 - (bits)) \
    )

typedef struct {
    __m256i a;
    __m256i b;
    __m256i c;
    __m256i d;
    __m256i e;
} Sha1State;

static inline uint32_t read_uint32_be(
    const uint8_t *input
) {
    return
        ((uint32_t)input[0] << 24) |
        ((uint32_t)input[1] << 16) |
        ((uint32_t)input[2] << 8) |
        (uint32_t)input[3];
}

static inline __m256i broadcast_uint32(
    uint32_t value
) {
    return _mm256_set1_epi32((int32_t)value);
}

static inline Sha1State initial_state(void) {
    Sha1State state;

    state.a = broadcast_uint32(
        UINT32_C(0x67452301)
    );

    state.b = broadcast_uint32(
        UINT32_C(0xEFCDAB89)
    );

    state.c = broadcast_uint32(
        UINT32_C(0x98BADCFE)
    );

    state.d = broadcast_uint32(
        UINT32_C(0x10325476)
    );

    state.e = broadcast_uint32(
        UINT32_C(0xC3D2E1F0)
    );

    return state;
}

static inline void expand_schedule(
    __m256i words[80]
) {
    for (size_t i = 16; i < 80; i++) {
        __m256i left = _mm256_xor_si256(
            words[i - 3],
            words[i - 8]
        );

        __m256i right = _mm256_xor_si256(
            words[i - 14],
            words[i - 16]
        );

        words[i] = ROTATE_LEFT32(
            _mm256_xor_si256(left, right),
            1
        );
    }
}


#define SHA1_CHOOSE(b, c, d) \
    _mm256_xor_si256( \
        (d), \
        _mm256_and_si256( \
            (b), \
            _mm256_xor_si256((c), (d)) \
        ) \
    )

#define SHA1_PARITY(b, c, d) \
    _mm256_xor_si256( \
        _mm256_xor_si256((b), (c)), \
        (d) \
    )

#define SHA1_MAJORITY(b, c, d) \
    _mm256_or_si256( \
        _mm256_and_si256((b), (c)), \
        _mm256_and_si256( \
            (d), \
            _mm256_or_si256((b), (c)) \
        ) \
    )

#define SHA1_ROUND(a, b, c, d, e, word, k, func) \
    do { \
        __m256i round_f = func((b), (c), (d)); \
        __m256i round_t = _mm256_add_epi32( \
            ROTATE_LEFT32((a), 5), \
            round_f \
        ); \
        round_t = _mm256_add_epi32(round_t, (e)); \
        round_t = _mm256_add_epi32(round_t, (k)); \
        (e) = _mm256_add_epi32(round_t, (word)); \
        (b) = ROTATE_LEFT32((b), 30); \
    } while (0)

#define SHA1_FIVE_ROUNDS(a, b, c, d, e, words, i, k, func) \
    do { \
        SHA1_ROUND( \
            a, b, c, d, e, (words)[(i)], k, func \
        ); \
        SHA1_ROUND( \
            e, a, b, c, d, (words)[(i) + 1], k, func \
        ); \
        SHA1_ROUND( \
            d, e, a, b, c, (words)[(i) + 2], k, func \
        ); \
        SHA1_ROUND( \
            c, d, e, a, b, (words)[(i) + 3], k, func \
        ); \
        SHA1_ROUND( \
            b, c, d, e, a, (words)[(i) + 4], k, func \
        ); \
    } while (0)


static inline void sha1_compress(
    Sha1State *state,
    const __m256i words[80]
) {
    __m256i a = state->a;
    __m256i b = state->b;
    __m256i c = state->c;
    __m256i d = state->d;
    __m256i e = state->e;

    const __m256i k0 = broadcast_uint32(
        UINT32_C(0x5A827999)
    );

    const __m256i k1 = broadcast_uint32(
        UINT32_C(0x6ED9EBA1)
    );

    const __m256i k2 = broadcast_uint32(
        UINT32_C(0x8F1BBCDC)
    );

    const __m256i k3 = broadcast_uint32(
        UINT32_C(0xCA62C1D6)
    );

    /*
     * Rounds 0-19: choose.
     */
    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 0, k0, SHA1_CHOOSE
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 5, k0, SHA1_CHOOSE
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 10, k0, SHA1_CHOOSE
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 15, k0, SHA1_CHOOSE
    );

    /*
     * Rounds 20-39: parity.
     */
    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 20, k1, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 25, k1, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 30, k1, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 35, k1, SHA1_PARITY
    );

    /*
     * Rounds 40-59: majority.
     */
    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 40, k2, SHA1_MAJORITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 45, k2, SHA1_MAJORITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 50, k2, SHA1_MAJORITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 55, k2, SHA1_MAJORITY
    );

    /*
     * Rounds 60-79: parity.
     */
    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 60, k3, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 65, k3, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 70, k3, SHA1_PARITY
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e,
        words, 75, k3, SHA1_PARITY
    );

    /*
     * All 80 rounds are complete.
     *
     * The rotating state arguments return
     * to their original logical positions
     * after each five-round group.
     */
    state->a = _mm256_add_epi32(state->a, a);
    state->b = _mm256_add_epi32(state->b, b);
    state->c = _mm256_add_epi32(state->c, c);
    state->d = _mm256_add_epi32(state->d, d);
    state->e = _mm256_add_epi32(state->e, e);
}


#define SHA1_ROLLING_WORD(words, t) \
    ((words)[(t) & 15] = ROTATE_LEFT32( \
        _mm256_xor_si256( \
            _mm256_xor_si256( \
                (words)[((t) - 3) & 15], \
                (words)[((t) - 8) & 15] \
            ), \
            _mm256_xor_si256( \
                (words)[((t) - 14) & 15], \
                (words)[((t) - 16) & 15] \
            ) \
        ), \
        1 \
    ))

#define SHA1_ROLLING_ROUND(a, b, c, d, e, words, t, k, func) \
    do { \
        const __m256i schedule_word = \
            SHA1_ROLLING_WORD(words, t); \
        SHA1_ROUND( \
            a, b, c, d, e, \
            schedule_word, k, func \
        ); \
    } while (0)

#define SHA1_ROLLING_FIVE(a, b, c, d, e, words, t, k, func) \
    do { \
        SHA1_ROLLING_ROUND( \
            a, b, c, d, e, words, (t), k, func \
        ); \
        SHA1_ROLLING_ROUND( \
            e, a, b, c, d, words, (t) + 1, k, func \
        ); \
        SHA1_ROLLING_ROUND( \
            d, e, a, b, c, words, (t) + 2, k, func \
        ); \
        SHA1_ROLLING_ROUND( \
            c, d, e, a, b, words, (t) + 3, k, func \
        ); \
        SHA1_ROLLING_ROUND( \
            b, c, d, e, a, words, (t) + 4, k, func \
        ); \
    } while (0)

static inline void sha1_compress_rolling(
    Sha1State *state,
    __m256i words[16]
) {
    __m256i a = state->a;
    __m256i b = state->b;
    __m256i c = state->c;
    __m256i d = state->d;
    __m256i e = state->e;

    const __m256i k0 = broadcast_uint32(
        UINT32_C(0x5A827999)
    );

    const __m256i k1 = broadcast_uint32(
        UINT32_C(0x6ED9EBA1)
    );

    const __m256i k2 = broadcast_uint32(
        UINT32_C(0x8F1BBCDC)
    );

    const __m256i k3 = broadcast_uint32(
        UINT32_C(0xCA62C1D6)
    );

    /*
     * Rounds 0-14 use the original message words.
     */
    SHA1_FIVE_ROUNDS(
        a, b, c, d, e, words, 0, k0, SHA1_CHOOSE
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e, words, 5, k0, SHA1_CHOOSE
    );

    SHA1_FIVE_ROUNDS(
        a, b, c, d, e, words, 10, k0, SHA1_CHOOSE
    );

    /*
     * Round 15 uses the final original word.
     * Rounds 16-19 generate new schedule words.
     */
    SHA1_ROUND(
        a, b, c, d, e, words[15], k0, SHA1_CHOOSE
    );

    SHA1_ROLLING_ROUND(
        e, a, b, c, d, words, 16, k0, SHA1_CHOOSE
    );

    SHA1_ROLLING_ROUND(
        d, e, a, b, c, words, 17, k0, SHA1_CHOOSE
    );

    SHA1_ROLLING_ROUND(
        c, d, e, a, b, words, 18, k0, SHA1_CHOOSE
    );

    SHA1_ROLLING_ROUND(
        b, c, d, e, a, words, 19, k0, SHA1_CHOOSE
    );

    /*
     * Rounds 20-39: parity.
     */
    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 20, k1, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 25, k1, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 30, k1, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 35, k1, SHA1_PARITY
    );

    /*
     * Rounds 40-59: majority.
     */
    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 40, k2, SHA1_MAJORITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 45, k2, SHA1_MAJORITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 50, k2, SHA1_MAJORITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 55, k2, SHA1_MAJORITY
    );

    /*
     * Rounds 60-79: parity.
     */
    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 60, k3, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 65, k3, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 70, k3, SHA1_PARITY
    );

    SHA1_ROLLING_FIVE(
        a, b, c, d, e, words, 75, k3, SHA1_PARITY
    );

    state->a = _mm256_add_epi32(state->a, a);
    state->b = _mm256_add_epi32(state->b, b);
    state->c = _mm256_add_epi32(state->c, c);
    state->d = _mm256_add_epi32(state->d, d);
    state->e = _mm256_add_epi32(state->e, e);
}

#undef SHA1_ROLLING_FIVE
#undef SHA1_ROLLING_ROUND
#undef SHA1_ROLLING_WORD


#undef SHA1_FIVE_ROUNDS
#undef SHA1_ROUND
#undef SHA1_MAJORITY
#undef SHA1_PARITY
#undef SHA1_CHOOSE


static inline void prepare_padding(
    __m256i padding[80]
) {
    const __m256i zero = _mm256_setzero_si256();

    padding[0] = broadcast_uint32(
        UINT32_C(0x80000000)
    );

    for (size_t i = 1; i < 15; i++) {
        padding[i] = zero;
    }

    /*
     * Original message length: 64 bytes,
     * represented as 512 bits.
     */
    padding[15] = broadcast_uint32(512);

    expand_schedule(padding);
}

static inline void prepare_message(
    __m256i message[16],
    const uint8_t *key
) {
    const __m256i key0 = broadcast_uint32(
        read_uint32_be(key)
    );

    const __m256i key1 = broadcast_uint32(
        read_uint32_be(key + 4)
    );

    const __m256i key2 = broadcast_uint32(
        read_uint32_be(key + 8)
    );

    const __m256i key3 = broadcast_uint32(
        read_uint32_be(key + 12)
    );

    const __m256i zero = _mm256_setzero_si256();

    message[0] = key0;
    message[1] = key1;
    message[2] = key0;
    message[3] = key1;

    message[4] = key2;
    message[5] = key3;
    message[6] = key2;
    message[7] = key3;

    for (size_t i = 8; i < 14; i++) {
        message[i] = zero;
    }
}


static inline void prepare_counters(
    __m256i message[16],
    uint64_t first_block,
    size_t active_lanes
) {
    /*
     * Fast path: generate eight consecutive
     * counters directly in SIMD registers.
     */
    if (active_lanes == LANES) {
        const __m256i offsets = _mm256_setr_epi32(
            0, 1, 2, 3, 4, 5, 6, 7
        );

        const __m256i base_low = broadcast_uint32(
            (uint32_t)first_block
        );

        const __m256i base_high = broadcast_uint32(
            (uint32_t)(first_block >> 32)
        );

        /*
         * Add lane offsets to the lower
         * 32 bits of the starting counter.
         */
        const __m256i low = _mm256_add_epi32(
            base_low,
            offsets
        );

        /*
         * AVX2 provides signed 32-bit comparisons.
         * Flipping the sign bit converts unsigned
         * ordering into signed ordering.
         */
        const __m256i sign_bit = broadcast_uint32(
            UINT32_C(0x80000000)
        );

        const __m256i biased_base =
            _mm256_xor_si256(
                base_low,
                sign_bit
            );

        const __m256i biased_low =
            _mm256_xor_si256(
                low,
                sign_bit
            );

        /*
         * An unsigned result smaller than the
         * original low word indicates overflow.
         *
         * Comparison produces either all zeroes
         * or all ones in each 32-bit lane.
         */
        const __m256i carry_mask =
            _mm256_cmpgt_epi32(
                biased_base,
                biased_low
            );

        /*
         * Subtracting an all-ones mask is
         * equivalent to adding one modulo 2^32.
         */
        const __m256i high = _mm256_sub_epi32(
            base_high,
            carry_mask
        );

        message[14] = high;
        message[15] = low;

        return;
    }

    /*
     * Partial batch: retain the scalar fallback.
     *
     * Unused lanes repeat the final valid
     * counter to avoid counter overflow.
     */
    uint32_t high[LANES];
    uint32_t low[LANES];

    for (size_t lane = 0; lane < LANES; lane++) {
        size_t offset =
            lane < active_lanes
                ? lane
                : active_lanes - 1;

        uint64_t counter =
            first_block + (uint64_t)offset;

        high[lane] = (uint32_t)(counter >> 32);
        low[lane] = (uint32_t)counter;
    }

    message[14] = _mm256_loadu_si256(
        (const rb_unaligned_m256i *)high
    );

    message[15] = _mm256_loadu_si256(
        (const rb_unaligned_m256i *)low
    );
}

static inline void write_digests(
    const Sha1State *state,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    /*
     * Interleave the 32-bit state words.
     *
     * Each operation works independently
     * within the two 128-bit AVX2 lanes.
     */
    const __m256i ab_lo = _mm256_unpacklo_epi32(
        state->a,
        state->b
    );

    const __m256i ab_hi = _mm256_unpackhi_epi32(
        state->a,
        state->b
    );

    const __m256i cd_lo = _mm256_unpacklo_epi32(
        state->c,
        state->d
    );

    const __m256i cd_hi = _mm256_unpackhi_epi32(
        state->c,
        state->d
    );

    /*
     * Assemble complete 128-bit digests.
     *
     * d04: digest 0, digest 4
     * d15: digest 1, digest 5
     * d26: digest 2, digest 6
     * d37: digest 3, digest 7
     */
    const __m256i d04 = _mm256_unpacklo_epi64(
        ab_lo,
        cd_lo
    );

    const __m256i d15 = _mm256_unpackhi_epi64(
        ab_lo,
        cd_lo
    );

    const __m256i d26 = _mm256_unpacklo_epi64(
        ab_hi,
        cd_hi
    );

    const __m256i d37 = _mm256_unpackhi_epi64(
        ab_hi,
        cd_hi
    );

    /*
     * Rearrange the 128-bit lanes so that
     * each vector contains consecutive digests.
     */
    const __m256i d01 = _mm256_permute2x128_si256(
        d04,
        d15,
        0x20
    );

    const __m256i d23 = _mm256_permute2x128_si256(
        d26,
        d37,
        0x20
    );

    const __m256i d45 = _mm256_permute2x128_si256(
        d04,
        d15,
        0x31
    );

    const __m256i d67 = _mm256_permute2x128_si256(
        d26,
        d37,
        0x31
    );

    /*
     * Reverse the bytes within each 32-bit word
     * to produce SHA-1 big-endian output.
     */
    const __m256i byte_swap = _mm256_setr_epi8(
         3,  2,  1,  0,
         7,  6,  5,  4,
        11, 10,  9,  8,
        15, 14, 13, 12,
         3,  2,  1,  0,
         7,  6,  5,  4,
        11, 10,  9,  8,
        15, 14, 13, 12
    );

    __m256i out01 = _mm256_shuffle_epi8(
        d01,
        byte_swap
    );

    __m256i out23 = _mm256_shuffle_epi8(
        d23,
        byte_swap
    );

    __m256i out45 = _mm256_shuffle_epi8(
        d45,
        byte_swap
    );

    __m256i out67 = _mm256_shuffle_epi8(
        d67,
        byte_swap
    );

    /*
     * Fast path: write all eight digests directly
     * into the caller's output buffer.
     */
    if (size == BATCH_SIZE) {
        if (input != NULL) {
            out01 = _mm256_xor_si256(out01, _mm256_loadu_si256((const rb_unaligned_m256i *)input));
            out23 = _mm256_xor_si256(out23, _mm256_loadu_si256((const rb_unaligned_m256i *)(input + 32)));
            out45 = _mm256_xor_si256(out45, _mm256_loadu_si256((const rb_unaligned_m256i *)(input + 64)));
            out67 = _mm256_xor_si256(out67, _mm256_loadu_si256((const rb_unaligned_m256i *)(input + 96)));
        }

        _mm256_storeu_si256(
            (rb_unaligned_m256i *)(output),
            out01
        );

        _mm256_storeu_si256(
            (rb_unaligned_m256i *)(output + 32),
            out23
        );

        _mm256_storeu_si256(
            (rb_unaligned_m256i *)(output + 64),
            out45
        );

        _mm256_storeu_si256(
            (rb_unaligned_m256i *)(output + 96),
            out67
        );

        return;
    }

    /*
     * Partial batch: serialize into a bounded
     * temporary buffer and copy only the
     * requested number of bytes.
     */
    uint8_t partial[BATCH_SIZE];

    _mm256_storeu_si256(
        (rb_unaligned_m256i *)(partial),
        out01
    );

    _mm256_storeu_si256(
        (rb_unaligned_m256i *)(partial + 32),
        out23
    );

    _mm256_storeu_si256(
        (rb_unaligned_m256i *)(partial + 64),
        out45
    );

    _mm256_storeu_si256(
        (rb_unaligned_m256i *)(partial + 96),
        out67
    );

    if (input != NULL) {
        for (size_t i = 0; i < size; i++) {
            partial[i] ^= input[i];
        }
    }

    memcpy(output, partial, size);
}


static inline int process_blocks(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t output_size
) {
    if (key == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    if (output_size == 0) {
        return RB_CRYPTO_OK;
    }

    if (output == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    size_t block_count =
        output_size / RB_CRYPTO_BLOCK_SIZE
        + (output_size % RB_CRYPTO_BLOCK_SIZE != 0);

    if (block_count - 1 > UINT64_MAX - first_block) {
        return RB_CRYPTO_COUNTER_OVERFLOW;
    }

    __m256i message[16];
    __m256i padding[80];

    prepare_padding(padding);

    size_t remaining = output_size;
    uint64_t counter = first_block;

    while (remaining > 0) {
        size_t batch_size = remaining < BATCH_SIZE
            ? remaining
            : BATCH_SIZE;

        size_t active_lanes =
            (batch_size + RB_CRYPTO_BLOCK_SIZE - 1) / RB_CRYPTO_BLOCK_SIZE;

        prepare_message(message, key);
        prepare_counters(message, counter, active_lanes);

        Sha1State state = initial_state();

        sha1_compress_rolling(&state, message);
        sha1_compress(&state, padding);

        write_digests(&state, input, output, batch_size);

        if (input != NULL) {
            input += batch_size;
        }

        output += batch_size;
        remaining -= batch_size;

        if (remaining > 0) {
            counter += active_lanes;
        }
    }

    return RB_CRYPTO_OK;
}


/* Raw keystream generation. */
int rb_avx2_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
) {
    return process_blocks(key, first_block, NULL, output, output_size);
}

/*
 * Fused encryption/decryption. Input and output must be disjoint
 * or identical (in-place). Partial overlap is unsupported.
 * The key must remain readable and unchanged throughout the call.
 */
int rb_avx2_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    if (size != 0 && input == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    return process_blocks(key, first_block, input, output, size);
}
