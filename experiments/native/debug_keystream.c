#include <CommonCrypto/CommonDigest.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define KEY_SIZE 16
#define BLOCK_SIZE 16
#define INPUT_SIZE 64

enum {
    KEYSTREAM_SUCCESS = 0,
    KEYSTREAM_INVALID_ARGUMENT = 1,
    KEYSTREAM_COUNTER_OVERFLOW = 2,
    KEYSTREAM_HASH_FAILURE = 3
};

static inline void write_uint64_be(
    uint8_t *destination,
    uint64_t value
) {
    destination[0] = (uint8_t)(value >> 56);
    destination[1] = (uint8_t)(value >> 48);
    destination[2] = (uint8_t)(value >> 40);
    destination[3] = (uint8_t)(value >> 32);
    destination[4] = (uint8_t)(value >> 24);
    destination[5] = (uint8_t)(value >> 16);
    destination[6] = (uint8_t)(value >> 8);
    destination[7] = (uint8_t)value;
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

    uint8_t input[INPUT_SIZE] = {0};
    uint8_t digest[CC_SHA1_DIGEST_LENGTH];

    memcpy(input, key, 8);
    memcpy(input + 8, key, 8);
    memcpy(input + 16, key + 8, 8);
    memcpy(input + 24, key + 8, 8);

    size_t remaining = output_size;

    for (size_t i = 0; i < block_count; i++) {
        uint64_t counter = first_block + (uint64_t)i;

        write_uint64_be(input + 56, counter);

        if (CC_SHA1(input, INPUT_SIZE, digest) == NULL) {
            return KEYSTREAM_HASH_FAILURE;
        }

        size_t copy_size =
            remaining < BLOCK_SIZE
            ? remaining
            : BLOCK_SIZE;

        memcpy(output, digest, copy_size);

        output += copy_size;
        remaining -= copy_size;
    }

    return KEYSTREAM_SUCCESS;
}
