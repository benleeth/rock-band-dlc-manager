#include <arm_neon.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if !defined(__aarch64__) || !defined(__ARM_FEATURE_SHA2)
#error "ARM64 SHA-1 hardware instructions are required."
#endif

#define BLOCK_SIZE 16
#define SHA1_ROUNDS 80

enum {
    KEYSTREAM_SUCCESS = 0,
    KEYSTREAM_INVALID_ARGUMENT = 1,
    KEYSTREAM_COUNTER_OVERFLOW = 2
};

static inline uint32_t rotate_left(
    uint32_t value,
    unsigned int bits
) {
    return (value << bits) | (value >> (32 - bits));
}

static inline uint32_t read_uint32_be(
    const uint8_t *source
) {
    return
        ((uint32_t)source[0] << 24) |
        ((uint32_t)source[1] << 16) |
        ((uint32_t)source[2] << 8) |
        (uint32_t)source[3];
}

static inline void expand_schedule(
    uint32_t words[SHA1_ROUNDS]
) {
    for (size_t i = 16; i < SHA1_ROUNDS; i++) {
        words[i] = rotate_left(
            words[i - 3] ^
            words[i - 8] ^
            words[i - 14] ^
            words[i - 16],
            1
        );
    }
}

static inline void sha1_compress_arm64(
    uint32x4_t *state_abcd,
    uint32_t *state_e,
    const uint32_t words[SHA1_ROUNDS]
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

    for (size_t i = 0; i < 20; i += 4) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(vld1q_u32(words + i), k0);

        abcd = vsha1cq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 20; i < 40; i += 4) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(vld1q_u32(words + i), k1);

        abcd = vsha1pq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 40; i < 60; i += 4) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(vld1q_u32(words + i), k2);

        abcd = vsha1mq_u32(abcd, e, wk);
        e = next_e;
    }

    for (size_t i = 60; i < 80; i += 4) {
        uint32_t next_e =
            vsha1h_u32(vgetq_lane_u32(abcd, 0));

        uint32x4_t wk =
            vaddq_u32(vld1q_u32(words + i), k3);

        abcd = vsha1pq_u32(abcd, e, wk);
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

    uint32_t message[SHA1_ROUNDS] = {0};
    uint32_t padding[SHA1_ROUNDS] = {0};

    uint32_t key0 = read_uint32_be(key);
    uint32_t key1 = read_uint32_be(key + 4);
    uint32_t key2 = read_uint32_be(key + 8);
    uint32_t key3 = read_uint32_be(key + 12);

    message[0] = key0;
    message[1] = key1;
    message[2] = key0;
    message[3] = key1;

    message[4] = key2;
    message[5] = key3;
    message[6] = key2;
    message[7] = key3;

    padding[0] = UINT32_C(0x80000000);
    padding[15] = UINT32_C(512);

    expand_schedule(padding);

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
        uint64_t counter = first_block + (uint64_t)i;

        message[14] = (uint32_t)(counter >> 32);
        message[15] = (uint32_t)counter;

        expand_schedule(message);

        uint32x4_t abcd = initial_abcd;
        uint32_t e = initial_e;

        sha1_compress_arm64(&abcd, &e, message);
        sha1_compress_arm64(&abcd, &e, padding);

        /*
         * Convert each 32-bit digest word from
         * little-endian to big-endian byte order.
         */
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
