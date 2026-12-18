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

static inline void expand_schedule(
    uint32x4_t schedule[ROUND_GROUPS]
) {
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
 * Prepare the fixed padding schedule.
 *
 * Expand the original message words before
 * adding the round constants.
 *
 * The expansion algorithm must operate on
 * the original words, not W[t] + K[t].
 */
static inline void prepare_padding(
    uint32x4_t padding[ROUND_GROUPS]
) {
    const uint32x4_t zero = vdupq_n_u32(0);

    padding[0] = vsetq_lane_u32(
        UINT32_C(0x80000000),
        zero,
        0
    );

    padding[1] = zero;
    padding[2] = zero;

    padding[3] = vsetq_lane_u32(
        UINT32_C(512),
        zero,
        3
    );

    expand_schedule(padding);

    const uint32x4_t k0 =
        vdupq_n_u32(UINT32_C(0x5A827999));

    const uint32x4_t k1 =
        vdupq_n_u32(UINT32_C(0x6ED9EBA1));

    const uint32x4_t k2 =
        vdupq_n_u32(UINT32_C(0x8F1BBCDC));

    const uint32x4_t k3 =
        vdupq_n_u32(UINT32_C(0xCA62C1D6));

    /*
     * Precompute W[t] + K[t] for every
     * four-round group.
     */
    for (size_t i = 0; i < 5; i++) {
        padding[i] = vaddq_u32(padding[i], k0);
    }

    for (size_t i = 5; i < 10; i++) {
        padding[i] = vaddq_u32(padding[i], k1);
    }

    for (size_t i = 10; i < 15; i++) {
        padding[i] = vaddq_u32(padding[i], k2);
    }

    for (size_t i = 15; i < 20; i++) {
        padding[i] = vaddq_u32(padding[i], k3);
    }
}

/*
 * Compress the variable message block.
 *
 * Its schedule changes with every counter,
 * so the round constants are added normally.
 */
static inline void sha1_compress(
    uint32x4_t *state_abcd,
    uint32_t *state_e,
    const uint32x4_t schedule[ROUND_GROUPS]
) {
    uint32x4_t abcd = *state_abcd;
    uint32_t e = *state_e;

    const uint32x4_t initial_abcd = abcd;
    const uint32_t initial_e = e;

    const uint32x4_t k0 =
        vdupq_n_u32(UINT32_C(0x5A827999));

    const uint32x4_t k1 =
        vdupq_n_u32(UINT32_C(0x6ED9EBA1));

    const uint32x4_t k2 =
        vdupq_n_u32(UINT32_C(0x8F1BBCDC));

    const uint32x4_t k3 =
        vdupq_n_u32(UINT32_C(0xCA62C1D6));

    for (size_t i = 0; i < 5; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(schedule[i], k0);

        abcd = vsha1cq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 5; i < 10; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(schedule[i], k1);

        abcd = vsha1pq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 10; i < 15; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(schedule[i], k2);

        abcd = vsha1mq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 15; i < 20; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(schedule[i], k3);

        abcd = vsha1pq_u32(abcd, e, wk);
        e = next_e;
    }

    *state_abcd = vaddq_u32(abcd, initial_abcd);
    *state_e = e + initial_e;
}

/*
 * Compress the fixed padding block.
 *
 * Every schedule vector already contains
 * its corresponding round constant.
 */
static inline void sha1_compress_precomputed(
    uint32x4_t *state_abcd,
    uint32_t *state_e,
    const uint32x4_t schedule[ROUND_GROUPS]
) {
    uint32x4_t abcd = *state_abcd;
    uint32_t e = *state_e;

    const uint32x4_t initial_abcd = abcd;
    const uint32_t initial_e = e;

    for (size_t i = 0; i < 5; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1cq_u32(
            abcd,
            e,
            schedule[i]
        );

        e = next_e;
    }

    for (size_t i = 5; i < 10; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1pq_u32(
            abcd,
            e,
            schedule[i]
        );

        e = next_e;
    }

    for (size_t i = 10; i < 15; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1mq_u32(
            abcd,
            e,
            schedule[i]
        );

        e = next_e;
    }

    for (size_t i = 15; i < 20; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1pq_u32(
            abcd,
            e,
            schedule[i]
        );

        e = next_e;
    }

    *state_abcd = vaddq_u32(abcd, initial_abcd);
    *state_e = e + initial_e;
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

    uint32x4_t message[ROUND_GROUPS];
    uint32x4_t padding[ROUND_GROUPS];

    const uint32_t key0 = read_uint32_be(key);
    const uint32_t key1 = read_uint32_be(key + 4);
    const uint32_t key2 = read_uint32_be(key + 8);
    const uint32_t key3 = read_uint32_be(key + 12);

    const uint32_t key_words_0[4] = {
        key0, key1, key0, key1
    };

    const uint32_t key_words_1[4] = {
        key2, key3, key2, key3
    };

    const uint32x4_t zero = vdupq_n_u32(0);

    message[0] = vld1q_u32(key_words_0);
    message[1] = vld1q_u32(key_words_1);
    message[2] = zero;

    /*
     * Prepare the complete padding schedule,
     * including its round constants.
     *
     * This is performed once per request.
     */
    prepare_padding(padding);

    const uint32_t initial_state[4] = {
        UINT32_C(0x67452301),
        UINT32_C(0xEFCDAB89),
        UINT32_C(0x98BADCFE),
        UINT32_C(0x10325476)
    };

    const uint32x4_t initial_abcd =
        vld1q_u32(initial_state);

    const uint32_t initial_e =
        UINT32_C(0xC3D2E1F0);

    size_t remaining = output_size;

    for (size_t i = 0; i < block_count; i++) {
        uint64_t counter =
            first_block + (uint64_t)i;

        uint32x4_t counter_words = zero;

        counter_words = vsetq_lane_u32(
            (uint32_t)(counter >> 32),
            counter_words,
            2
        );

        counter_words = vsetq_lane_u32(
            (uint32_t)counter,
            counter_words,
            3
        );

        message[3] = counter_words;

        expand_schedule(message);

        uint32x4_t abcd = initial_abcd;
        uint32_t e = initial_e;

        /*
         * First compression: variable message.
         */
        sha1_compress(
            &abcd,
            &e,
            message
        );

        /*
         * Second compression: fixed padding
         * with precomputed round constants.
         */
        sha1_compress_precomputed(
            &abcd,
            &e,
            padding
        );

        uint8x16_t digest =
            vrev32q_u8(vreinterpretq_u8_u32(abcd));

        if (remaining >= BLOCK_SIZE) {
            vst1q_u8(output, digest);

            output += BLOCK_SIZE;
            remaining -= BLOCK_SIZE;
        } else {
            uint8_t partial[BLOCK_SIZE];

            vst1q_u8(partial, digest);

            memcpy(output, partial, remaining);

            remaining = 0;
        }
    }

    return KEYSTREAM_SUCCESS;
}
