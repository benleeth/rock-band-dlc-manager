#include "rb_crypto_internal.h"

#include <string.h>

#define SHA1_ROUNDS 80u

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

static inline void write_uint32_be(
    uint8_t *destination,
    uint32_t value
) {
    destination[0] = (uint8_t)(value >> 24);
    destination[1] = (uint8_t)(value >> 16);
    destination[2] = (uint8_t)(value >> 8);
    destination[3] = (uint8_t)value;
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

static inline void sha1_compress(
    uint32_t state[5],
    const uint32_t words[SHA1_ROUNDS]
) {
    uint32_t a = state[0];
    uint32_t b = state[1];
    uint32_t c = state[2];
    uint32_t d = state[3];
    uint32_t e = state[4];

    uint32_t f;
    uint32_t temp;

    for (size_t i = 0; i < 20; i++) {
        f = (b & c) | (~b & d);

        temp = rotate_left(a, 5)
            + f
            + e
            + UINT32_C(0x5A827999)
            + words[i];

        e = d;
        d = c;
        c = rotate_left(b, 30);
        b = a;
        a = temp;
    }

    for (size_t i = 20; i < 40; i++) {
        f = b ^ c ^ d;

        temp = rotate_left(a, 5)
            + f
            + e
            + UINT32_C(0x6ED9EBA1)
            + words[i];

        e = d;
        d = c;
        c = rotate_left(b, 30);
        b = a;
        a = temp;
    }

    for (size_t i = 40; i < 60; i++) {
        f = (b & c) | (b & d) | (c & d);

        temp = rotate_left(a, 5)
            + f
            + e
            + UINT32_C(0x8F1BBCDC)
            + words[i];

        e = d;
        d = c;
        c = rotate_left(b, 30);
        b = a;
        a = temp;
    }

    for (size_t i = 60; i < 80; i++) {
        f = b ^ c ^ d;

        temp = rotate_left(a, 5)
            + f
            + e
            + UINT32_C(0xCA62C1D6)
            + words[i];

        e = d;
        d = c;
        c = rotate_left(b, 30);
        b = a;
        a = temp;
    }

    state[0] += a;
    state[1] += b;
    state[2] += c;
    state[3] += d;
    state[4] += e;
}

static inline void write_digest(
    uint8_t *destination,
    const uint32_t state[5]
) {
    write_uint32_be(destination, state[0]);
    write_uint32_be(destination + 4, state[1]);
    write_uint32_be(destination + 8, state[2]);
    write_uint32_be(destination + 12, state[3]);
}

static int process_blocks(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    if (key == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    if (size == 0) {
        return RB_CRYPTO_OK;
    }

    if (output == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    size_t block_count =
        size / RB_CRYPTO_BLOCK_SIZE
        + (size % RB_CRYPTO_BLOCK_SIZE != 0);

    if (block_count - 1 > UINT64_MAX - first_block) {
        return RB_CRYPTO_COUNTER_OVERFLOW;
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

    /*
     * SHA-1 padding for an exactly 64-byte message.
     *
     * The original message length is 512 bits.
     * This second compression block never changes.
     */
    padding[0] = UINT32_C(0x80000000);
    padding[15] = UINT32_C(512);

    expand_schedule(padding);

    size_t remaining = size;

    for (size_t i = 0; i < block_count; i++) {
        uint64_t counter = first_block + (uint64_t)i;

        message[14] = (uint32_t)(counter >> 32);
        message[15] = (uint32_t)counter;

        expand_schedule(message);

        uint32_t state[5] = {
            UINT32_C(0x67452301),
            UINT32_C(0xEFCDAB89),
            UINT32_C(0x98BADCFE),
            UINT32_C(0x10325476),
            UINT32_C(0xC3D2E1F0)
        };

        sha1_compress(state, message);
        sha1_compress(state, padding);

        size_t count = remaining >= RB_CRYPTO_BLOCK_SIZE
            ? RB_CRYPTO_BLOCK_SIZE
            : remaining;

        if (input == NULL && count == RB_CRYPTO_BLOCK_SIZE) {
            /*
             * Full keystream blocks can be written directly
             * without an intermediate digest buffer.
             */
            write_digest(output, state);
        } else {
            uint8_t digest[RB_CRYPTO_BLOCK_SIZE];

            write_digest(digest, state);

            if (input != NULL) {
                /*
                 * Fused encryption/decryption.
                 *
                 * Reading each input byte before writing
                 * its corresponding output byte supports
                 * exact in-place processing.
                 */
                for (size_t j = 0; j < count; j++) {
                    output[j] = input[j] ^ digest[j];
                }

                input += count;
            } else {
                memcpy(output, digest, count);
            }
        }

        output += count;
        remaining -= count;
    }

    return RB_CRYPTO_OK;
}

int rb_scalar_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
) {
    return process_blocks(
        key,
        first_block,
        NULL,
        output,
        output_size
    );
}

int rb_scalar_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    if (size != 0 && input == NULL) {
        return RB_CRYPTO_INVALID_ARGUMENT;
    }

    return process_blocks(
        key,
        first_block,
        input,
        output,
        size
    );
}
