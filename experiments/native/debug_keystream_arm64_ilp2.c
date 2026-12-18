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

static inline void expand_schedule_pair(
    uint32x4_t schedule0[ROUND_GROUPS],
    uint32x4_t schedule1[ROUND_GROUPS]
) {
    for (size_t i = 4; i < ROUND_GROUPS; i++) {
        uint32x4_t temporary0 = vsha1su0q_u32(
            schedule0[i - 4],
            schedule0[i - 3],
            schedule0[i - 2]
        );

        uint32x4_t temporary1 = vsha1su0q_u32(
            schedule1[i - 4],
            schedule1[i - 3],
            schedule1[i - 2]
        );

        schedule0[i] = vsha1su1q_u32(
            temporary0,
            schedule0[i - 1]
        );

        schedule1[i] = vsha1su1q_u32(
            temporary1,
            schedule1[i - 1]
        );
    }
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
 * Single-hash compression.
 *
 * Used for the final block when the number of
 * requested keystream blocks is odd.
 */
static inline void sha1_compress(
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
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1cq_u32(
            abcd,
            e,
            vaddq_u32(schedule[i], k0)
        );

        e = next_e;
    }

    for (size_t i = 5; i < 10; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1pq_u32(
            abcd,
            e,
            vaddq_u32(schedule[i], k1)
        );

        e = next_e;
    }

    for (size_t i = 10; i < 15; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1mq_u32(
            abcd,
            e,
            vaddq_u32(schedule[i], k2)
        );

        e = next_e;
    }

    for (size_t i = 15; i < 20; i++) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        abcd = vsha1pq_u32(
            abcd,
            e,
            vaddq_u32(schedule[i], k3)
        );

        e = next_e;
    }

    state->abcd = vaddq_u32(
        abcd,
        original_abcd
    );

    state->e = e + original_e;
}

/*
 * Two independent SHA-1 compression operations.
 *
 * Interleaving the state updates gives the CPU
 * independent instruction dependency chains.
 */
static inline void sha1_compress_pair(
    Sha1State *state0,
    Sha1State *state1,
    const uint32x4_t schedule0[ROUND_GROUPS],
    const uint32x4_t schedule1[ROUND_GROUPS]
) {
    uint32x4_t abcd0 = state0->abcd;
    uint32x4_t abcd1 = state1->abcd;

    uint32_t e0 = state0->e;
    uint32_t e1 = state1->e;

    const uint32x4_t original_abcd0 = abcd0;
    const uint32x4_t original_abcd1 = abcd1;

    const uint32_t original_e0 = e0;
    const uint32_t original_e1 = e1;

    const uint32x4_t k0 =
        vdupq_n_u32(UINT32_C(0x5A827999));

    const uint32x4_t k1 =
        vdupq_n_u32(UINT32_C(0x6ED9EBA1));

    const uint32x4_t k2 =
        vdupq_n_u32(UINT32_C(0x8F1BBCDC));

    const uint32x4_t k3 =
        vdupq_n_u32(UINT32_C(0xCA62C1D6));

    for (size_t i = 0; i < 5; i++) {
        uint32_t next_e0 =
            vsha1h_u32(vgetq_lane_u32(abcd0, 0));

        uint32_t next_e1 =
            vsha1h_u32(vgetq_lane_u32(abcd1, 0));

        uint32x4_t wk0 =
            vaddq_u32(schedule0[i], k0);

        uint32x4_t wk1 =
            vaddq_u32(schedule1[i], k0);

        abcd0 = vsha1cq_u32(abcd0, e0, wk0);
        abcd1 = vsha1cq_u32(abcd1, e1, wk1);

        e0 = next_e0;
        e1 = next_e1;
    }

    for (size_t i = 5; i < 10; i++) {
        uint32_t next_e0 =
            vsha1h_u32(vgetq_lane_u32(abcd0, 0));

        uint32_t next_e1 =
            vsha1h_u32(vgetq_lane_u32(abcd1, 0));

        uint32x4_t wk0 =
            vaddq_u32(schedule0[i], k1);

        uint32x4_t wk1 =
            vaddq_u32(schedule1[i], k1);

        abcd0 = vsha1pq_u32(abcd0, e0, wk0);
        abcd1 = vsha1pq_u32(abcd1, e1, wk1);

        e0 = next_e0;
        e1 = next_e1;
    }

    for (size_t i = 10; i < 15; i++) {
        uint32_t next_e0 =
            vsha1h_u32(vgetq_lane_u32(abcd0, 0));

        uint32_t next_e1 =
            vsha1h_u32(vgetq_lane_u32(abcd1, 0));

        uint32x4_t wk0 =
            vaddq_u32(schedule0[i], k2);

        uint32x4_t wk1 =
            vaddq_u32(schedule1[i], k2);

        abcd0 = vsha1mq_u32(abcd0, e0, wk0);
        abcd1 = vsha1mq_u32(abcd1, e1, wk1);

        e0 = next_e0;
        e1 = next_e1;
    }

    for (size_t i = 15; i < 20; i++) {
        uint32_t next_e0 =
            vsha1h_u32(vgetq_lane_u32(abcd0, 0));

        uint32_t next_e1 =
            vsha1h_u32(vgetq_lane_u32(abcd1, 0));

        uint32x4_t wk0 =
            vaddq_u32(schedule0[i], k3);

        uint32x4_t wk1 =
            vaddq_u32(schedule1[i], k3);

        abcd0 = vsha1pq_u32(abcd0, e0, wk0);
        abcd1 = vsha1pq_u32(abcd1, e1, wk1);

        e0 = next_e0;
        e1 = next_e1;
    }

    state0->abcd = vaddq_u32(
        abcd0,
        original_abcd0
    );

    state1->abcd = vaddq_u32(
        abcd1,
        original_abcd1
    );

    state0->e = e0 + original_e0;
    state1->e = e1 + original_e1;
}

static inline uint8x16_t state_digest(
    Sha1State state
) {
    return vrev32q_u8(
        vreinterpretq_u8_u32(state.abcd)
    );
}

static inline void write_digest(
    uint8_t *output,
    Sha1State state,
    size_t size
) {
    uint8x16_t digest = state_digest(state);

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

    uint32x4_t message0[ROUND_GROUPS];
    uint32x4_t message1[ROUND_GROUPS];
    uint32x4_t padding[ROUND_GROUPS];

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

    const uint32x4_t zero = vdupq_n_u32(0);

    message0[0] = vld1q_u32(key_words0);
    message0[1] = vld1q_u32(key_words1);
    message0[2] = zero;

    message1[0] = message0[0];
    message1[1] = message0[1];
    message1[2] = zero;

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

    const Sha1State initial = initial_state();

    size_t processed = 0;
    size_t remaining = output_size;

    /*
     * Process two complete keystream blocks
     * per iteration.
     */
    while (remaining >= 2 * BLOCK_SIZE) {
        uint64_t counter0 =
            first_block + (uint64_t)processed;

        uint64_t counter1 = counter0 + 1;

        message0[3] = counter_vector(counter0);
        message1[3] = counter_vector(counter1);

        expand_schedule_pair(message0, message1);

        Sha1State state0 = initial;
        Sha1State state1 = initial;

        sha1_compress_pair(
            &state0,
            &state1,
            message0,
            message1
        );

        /*
         * Both hashes use the same fixed
         * second-block padding schedule.
         */
        sha1_compress_pair(
            &state0,
            &state1,
            padding,
            padding
        );

        vst1q_u8(output, state_digest(state0));

        vst1q_u8(
            output + BLOCK_SIZE,
            state_digest(state1)
        );

        output += 2 * BLOCK_SIZE;
        remaining -= 2 * BLOCK_SIZE;
        processed += 2;
    }

    /*
     * Handle any remaining complete or
     * partial keystream blocks.
     *
     * At most 31 bytes remain.
     */
    while (remaining > 0) {
        uint64_t counter =
            first_block + (uint64_t)processed;

        message0[3] = counter_vector(counter);

        expand_schedule(message0);

        Sha1State state = initial;

        sha1_compress(&state, message0);
        sha1_compress(&state, padding);

        size_t write_size =
            remaining < BLOCK_SIZE
                ? remaining
                : BLOCK_SIZE;

        write_digest(output, state, write_size);

        output += write_size;
        remaining -= write_size;
        processed++;
    }

    return KEYSTREAM_SUCCESS;
}
