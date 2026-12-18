
#include <immintrin.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if !defined(__x86_64__) || !defined(__AVX2__)
#error "This implementation requires x86-64 with AVX2."
#endif

#define BLOCK_SIZE 16
#define LANES 8
#define BATCH_SIZE (BLOCK_SIZE * LANES)

enum {
    KEYSTREAM_SUCCESS = 0,
    KEYSTREAM_INVALID_ARGUMENT = 1,
    KEYSTREAM_COUNTER_OVERFLOW = 2
};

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

static inline void write_uint32_be(
    uint8_t *output,
    uint32_t value
) {
    output[0] = (uint8_t)(value >> 24);
    output[1] = (uint8_t)(value >> 16);
    output[2] = (uint8_t)(value >> 8);
    output[3] = (uint8_t)value;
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

static inline void add_round_constants(
    __m256i words[80]
) {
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

    for (size_t i = 0; i < 20; i++) {
        words[i] = _mm256_add_epi32(
            words[i], k0
        );
    }

    for (size_t i = 20; i < 40; i++) {
        words[i] = _mm256_add_epi32(
            words[i], k1
        );
    }

    for (size_t i = 40; i < 60; i++) {
        words[i] = _mm256_add_epi32(
            words[i], k2
        );
    }

    for (size_t i = 60; i < 80; i++) {
        words[i] = _mm256_add_epi32(
            words[i], k3
        );
    }
}

static inline void sha1_compress(
    Sha1State *state,
    const __m256i words[80]
) {
    __m256i a = state->a;
    __m256i b = state->b;
    __m256i c = state->c;
    __m256i d = state->d;
    __m256i e = state->e;

    /*
     * The supplied schedule already contains
     * the corresponding SHA-1 round constants.
     */

    /*
     * Rounds 0-19: choose.
     */
    for (size_t i = 0; i < 20; i++) {
        __m256i f = _mm256_xor_si256(
            d,
            _mm256_and_si256(
                b,
                _mm256_xor_si256(c, d)
            )
        );

        __m256i temp = _mm256_add_epi32(
            ROTATE_LEFT32(a, 5),
            f
        );

        temp = _mm256_add_epi32(temp, e);
        temp = _mm256_add_epi32(temp, words[i]);

        e = d;
        d = c;
        c = ROTATE_LEFT32(b, 30);
        b = a;
        a = temp;
    }

    /*
     * Rounds 20-39: parity.
     */
    for (size_t i = 20; i < 40; i++) {
        __m256i f = _mm256_xor_si256(
            _mm256_xor_si256(b, c),
            d
        );

        __m256i temp = _mm256_add_epi32(
            ROTATE_LEFT32(a, 5),
            f
        );

        temp = _mm256_add_epi32(temp, e);
        temp = _mm256_add_epi32(temp, words[i]);

        e = d;
        d = c;
        c = ROTATE_LEFT32(b, 30);
        b = a;
        a = temp;
    }

    /*
     * Rounds 40-59: majority.
     */
    for (size_t i = 40; i < 60; i++) {
        __m256i f = _mm256_or_si256(
            _mm256_and_si256(b, c),
            _mm256_and_si256(
                d,
                _mm256_or_si256(b, c)
            )
        );

        __m256i temp = _mm256_add_epi32(
            ROTATE_LEFT32(a, 5),
            f
        );

        temp = _mm256_add_epi32(temp, e);
        temp = _mm256_add_epi32(temp, words[i]);

        e = d;
        d = c;
        c = ROTATE_LEFT32(b, 30);
        b = a;
        a = temp;
    }

    /*
     * Rounds 60-79: parity.
     */
    for (size_t i = 60; i < 80; i++) {
        __m256i f = _mm256_xor_si256(
            _mm256_xor_si256(b, c),
            d
        );

        __m256i temp = _mm256_add_epi32(
            ROTATE_LEFT32(a, 5),
            f
        );

        temp = _mm256_add_epi32(temp, e);
        temp = _mm256_add_epi32(temp, words[i]);

        e = d;
        d = c;
        c = ROTATE_LEFT32(b, 30);
        b = a;
        a = temp;
    }

    state->a = _mm256_add_epi32(state->a, a);
    state->b = _mm256_add_epi32(state->b, b);
    state->c = _mm256_add_epi32(state->c, c);
    state->d = _mm256_add_epi32(state->d, d);
    state->e = _mm256_add_epi32(state->e, e);
}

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

    padding[15] = broadcast_uint32(512);

    expand_schedule(padding);
    add_round_constants(padding);
}

static inline void prepare_message(
    __m256i message[80],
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
    __m256i message[80],
    uint64_t first_block,
    size_t active_lanes
) {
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
        (const __m256i_u *)high
    );

    message[15] = _mm256_loadu_si256(
        (const __m256i_u *)low
    );
}

static inline void write_digests(
    const Sha1State *state,
    uint8_t *output,
    size_t size
) {
    uint32_t a[LANES];
    uint32_t b[LANES];
    uint32_t c[LANES];
    uint32_t d[LANES];

    _mm256_storeu_si256(
        (__m256i_u *)a,
        state->a
    );

    _mm256_storeu_si256(
        (__m256i_u *)b,
        state->b
    );

    _mm256_storeu_si256(
        (__m256i_u *)c,
        state->c
    );

    _mm256_storeu_si256(
        (__m256i_u *)d,
        state->d
    );

    size_t remaining = size;

    for (
        size_t lane = 0;
        lane < LANES && remaining > 0;
        lane++
    ) {
        uint8_t digest[BLOCK_SIZE];

        write_uint32_be(digest, a[lane]);
        write_uint32_be(digest + 4, b[lane]);
        write_uint32_be(digest + 8, c[lane]);
        write_uint32_be(digest + 12, d[lane]);

        size_t count =
            remaining < BLOCK_SIZE
                ? remaining
                : BLOCK_SIZE;

        memcpy(output, digest, count);

        output += count;
        remaining -= count;
    }
}

int rb_debug_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
) {
    if (key == NULL) {
        return KEYSTREAM_INVALID_ARGUMENT;
    }

    if (output_size == 0) {
        return KEYSTREAM_SUCCESS;
    }

    if (output == NULL) {
        return KEYSTREAM_INVALID_ARGUMENT;
    }

    size_t block_count =
        output_size / BLOCK_SIZE
        + (output_size % BLOCK_SIZE != 0);

    if (block_count - 1 > UINT64_MAX - first_block) {
        return KEYSTREAM_COUNTER_OVERFLOW;
    }

    __m256i message[80];
    __m256i padding[80];

    prepare_padding(padding);

    size_t remaining = output_size;
    uint64_t counter = first_block;

    while (remaining > 0) {
        size_t batch_bytes =
            remaining < BATCH_SIZE
                ? remaining
                : BATCH_SIZE;

        size_t active_lanes =
            batch_bytes / BLOCK_SIZE
            + (batch_bytes % BLOCK_SIZE != 0);

        /*
         * Restore the original message words.
         * The previous iteration modified them
         * by adding the round constants.
         */
        prepare_message(message, key);

        prepare_counters(
            message,
            counter,
            active_lanes
        );

        expand_schedule(message);
        add_round_constants(message);

        Sha1State state = initial_state();

        sha1_compress(&state, message);
        sha1_compress(&state, padding);

        write_digests(
            &state,
            output,
            batch_bytes
        );

        output += batch_bytes;
        remaining -= batch_bytes;

        if (remaining > 0) {
            counter += (uint64_t)active_lanes;
        }
    }

    return KEYSTREAM_SUCCESS;
}
