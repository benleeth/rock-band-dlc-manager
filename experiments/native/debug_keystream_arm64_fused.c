#include <arm_neon.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if !defined(__aarch64__) || !defined(__ARM_FEATURE_SHA2)
#error "ARM64 SHA-1 hardware instructions are required."
#endif

#define BLOCK_SIZE 16
#define ROUND_GROUPS 20

enum {
    KEYSTREAM_SUCCESS = 0,
    KEYSTREAM_INVALID_ARGUMENT = 1,
    KEYSTREAM_COUNTER_OVERFLOW = 2
};

typedef struct {
    uint32x4_t abcd;
    uint32_t e;
} Sha1State;

static inline uint32_t read_uint32_be(
    const uint8_t *source
) {
    return
        ((uint32_t)source[0] << 24) |
        ((uint32_t)source[1] << 16) |
        ((uint32_t)source[2] << 8) |
        (uint32_t)source[3];
}

static inline uint32x4_t expand_words(
    uint32x4_t w0,
    uint32x4_t w1,
    uint32x4_t w2,
    uint32x4_t w3
) {
    return vsha1su1q_u32(
        vsha1su0q_u32(w0, w1, w2),
        w3
    );
}

static inline Sha1State initial_state(void) {
    const uint32_t words[4] = {
        UINT32_C(0x67452301),
        UINT32_C(0xEFCDAB89),
        UINT32_C(0x98BADCFE),
        UINT32_C(0x10325476)
    };

    Sha1State state = {
        .abcd = vld1q_u32(words),
        .e = UINT32_C(0xC3D2E1F0)
    };

    return state;
}

static inline uint32x4_t counter_vector(
    uint64_t counter
) {
    uint32x4_t words = vdupq_n_u32(0);

    words = vsetq_lane_u32(
        (uint32_t)(counter >> 32),
        words,
        2
    );

    words = vsetq_lane_u32(
        (uint32_t)counter,
        words,
        3
    );

    return words;
}

/*
 * Execute four SHA-1 rounds.
 *
 * The next E value must be derived from
 * the state before executing these rounds.
 */
#define SHA1_STEP(operation, words, constant)       \
    do {                                           \
        uint32_t next_e = vsha1h_u32(               \
            vgetq_lane_u32(abcd, 0)                 \
        );                                         \
                                                   \
        abcd = operation(                          \
            abcd,                                  \
            e,                                     \
            vaddq_u32((words), (constant))          \
        );                                         \
                                                   \
        e = next_e;                                \
    } while (0)

/*
 * Execute four rounds and replace the oldest
 * schedule vector with the next four words.
 *
 * Expansion depends only on the schedule,
 * not on the current SHA-1 compression state.
 */
#define SHA1_STEP_EXPAND(operation, a, b, c, d, k) \
    do {                                           \
        uint32x4_t next_words = expand_words(      \
            (a), (b), (c), (d)                    \
        );                                         \
                                                   \
        SHA1_STEP(operation, (a), (k));            \
                                                   \
        (a) = next_words;                          \
    } while (0)

/*
 * Compress the variable 64-byte message
 * using a rolling four-vector schedule.
 */
static inline void sha1_compress_fused(
    Sha1State *state,
    uint32x4_t w0,
    uint32x4_t w1,
    uint32x4_t w2,
    uint32x4_t w3
) {
    uint32x4_t abcd = state->abcd;
    uint32_t e = state->e;

    const uint32x4_t original_abcd = abcd;
    const uint32_t original_e = e;

    const uint32x4_t k0 =
        vdupq_n_u32(UINT32_C(0x5A827999));

    const uint32x4_t k1 =
        vdupq_n_u32(UINT32_C(0x6ED9EBA1));

    const uint32x4_t k2 =
        vdupq_n_u32(UINT32_C(0x8F1BBCDC));

    const uint32x4_t k3 =
        vdupq_n_u32(UINT32_C(0xCA62C1D6));

    /*
     * Rounds 0-19: Choose
     */
    SHA1_STEP_EXPAND(
        vsha1cq_u32, w0, w1, w2, w3, k0
    );

    SHA1_STEP_EXPAND(
        vsha1cq_u32, w1, w2, w3, w0, k0
    );

    SHA1_STEP_EXPAND(
        vsha1cq_u32, w2, w3, w0, w1, k0
    );

    SHA1_STEP_EXPAND(
        vsha1cq_u32, w3, w0, w1, w2, k0
    );

    SHA1_STEP_EXPAND(
        vsha1cq_u32, w0, w1, w2, w3, k0
    );

    /*
     * Rounds 20-39: Parity
     */
    SHA1_STEP_EXPAND(
        vsha1pq_u32, w1, w2, w3, w0, k1
    );

    SHA1_STEP_EXPAND(
        vsha1pq_u32, w2, w3, w0, w1, k1
    );

    SHA1_STEP_EXPAND(
        vsha1pq_u32, w3, w0, w1, w2, k1
    );

    SHA1_STEP_EXPAND(
        vsha1pq_u32, w0, w1, w2, w3, k1
    );

    SHA1_STEP_EXPAND(
        vsha1pq_u32, w1, w2, w3, w0, k1
    );

    /*
     * Rounds 40-59: Majority
     */
    SHA1_STEP_EXPAND(
        vsha1mq_u32, w2, w3, w0, w1, k2
    );

    SHA1_STEP_EXPAND(
        vsha1mq_u32, w3, w0, w1, w2, k2
    );

    SHA1_STEP_EXPAND(
        vsha1mq_u32, w0, w1, w2, w3, k2
    );

    SHA1_STEP_EXPAND(
        vsha1mq_u32, w1, w2, w3, w0, k2
    );

    SHA1_STEP_EXPAND(
        vsha1mq_u32, w2, w3, w0, w1, k2
    );

    /*
     * Rounds 60-63: Parity
     *
     * Generate the final schedule vector,
     * containing words 76-79.
     */
    SHA1_STEP_EXPAND(
        vsha1pq_u32, w3, w0, w1, w2, k3
    );

    /*
     * Rounds 64-79: Parity
     *
     * All remaining schedule words have
     * already been generated.
     */
    SHA1_STEP(vsha1pq_u32, w0, k3);
    SHA1_STEP(vsha1pq_u32, w1, k3);
    SHA1_STEP(vsha1pq_u32, w2, k3);
    SHA1_STEP(vsha1pq_u32, w3, k3);

    state->abcd = vaddq_u32(
        abcd,
        original_abcd
    );

    state->e = e + original_e;
}

/*
 * Expand the fixed second-block padding
 * schedule once per keystream request.
 */
static inline void prepare_padding(
    uint32x4_t schedule[ROUND_GROUPS]
) {
    const uint32x4_t zero = vdupq_n_u32(0);

    schedule[0] = vsetq_lane_u32(
        UINT32_C(0x80000000),
        zero,
        0
    );

    schedule[1] = zero;
    schedule[2] = zero;

    schedule[3] = vsetq_lane_u32(
        UINT32_C(512),
        zero,
        3
    );

    for (size_t i = 4; i < ROUND_GROUPS; i++) {
        schedule[i] = expand_words(
            schedule[i - 4],
            schedule[i - 3],
            schedule[i - 2],
            schedule[i - 1]
        );
    }
}

/*
 * Compress the fixed padding block using
 * its precomputed message schedule.
 */
static inline void sha1_compress_padding(
    Sha1State *state,
    const uint32x4_t schedule[ROUND_GROUPS]
) {
    uint32x4_t abcd = state->abcd;
    uint32_t e = state->e;

    const uint32x4_t original_abcd = abcd;
    const uint32_t original_e = e;

    const uint32x4_t k0 =
        vdupq_n_u32(UINT32_C(0x5A827999));

    const uint32x4_t k1 =
        vdupq_n_u32(UINT32_C(0x6ED9EBA1));

    const uint32x4_t k2 =
        vdupq_n_u32(UINT32_C(0x8F1BBCDC));

    const uint32x4_t k3 =
        vdupq_n_u32(UINT32_C(0xCA62C1D6));

    for (size_t i = 0; i < 5; i++) {
        SHA1_STEP(
            vsha1cq_u32,
            schedule[i],
            k0
        );
    }

    for (size_t i = 5; i < 10; i++) {
        SHA1_STEP(
            vsha1pq_u32,
            schedule[i],
            k1
        );
    }

    for (size_t i = 10; i < 15; i++) {
        SHA1_STEP(
            vsha1mq_u32,
            schedule[i],
            k2
        );
    }

    for (size_t i = 15; i < 20; i++) {
        SHA1_STEP(
            vsha1pq_u32,
            schedule[i],
            k3
        );
    }

    state->abcd = vaddq_u32(
        abcd,
        original_abcd
    );

    state->e = e + original_e;
}

#undef SHA1_STEP_EXPAND
#undef SHA1_STEP

static inline void write_digest(
    uint8_t *output,
    Sha1State state,
    size_t size
) {
    uint8x16_t digest = vrev32q_u8(
        vreinterpretq_u8_u32(state.abcd)
    );

    if (size == BLOCK_SIZE) {
        vst1q_u8(output, digest);
    } else {
        uint8_t partial[BLOCK_SIZE];

        vst1q_u8(partial, digest);

        memcpy(output, partial, size);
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

    const uint32_t key0 = read_uint32_be(key);
    const uint32_t key1 = read_uint32_be(key + 4);
    const uint32_t key2 = read_uint32_be(key + 8);
    const uint32_t key3 = read_uint32_be(key + 12);

    const uint32_t key_words0[4] = {
        key0, key1, key0, key1
    };

    const uint32_t key_words1[4] = {
        key2, key3, key2, key3
    };

    const uint32x4_t w0 = vld1q_u32(key_words0);
    const uint32x4_t w1 = vld1q_u32(key_words1);
    const uint32x4_t w2 = vdupq_n_u32(0);

    uint32x4_t padding[ROUND_GROUPS];

    prepare_padding(padding);

    const Sha1State initial = initial_state();

    size_t remaining = output_size;

    for (size_t i = 0; i < block_count; i++) {
        uint64_t counter =
            first_block + (uint64_t)i;

        uint32x4_t w3 = counter_vector(counter);

        Sha1State state = initial;

        sha1_compress_fused(
            &state,
            w0,
            w1,
            w2,
            w3
        );

        sha1_compress_padding(
            &state,
            padding
        );

        size_t write_size =
            remaining < BLOCK_SIZE
                ? remaining
                : BLOCK_SIZE;

        write_digest(
            output,
            state,
            write_size
        );

        output += write_size;
        remaining -= write_size;
    }

    return KEYSTREAM_SUCCESS;
}
