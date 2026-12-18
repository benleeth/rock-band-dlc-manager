#include <CommonCrypto/CommonDigest.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BLOCK_SIZE 16
#define DEFAULT_CHUNK_SIZE (256 * 1024)

enum {
    KEYSTREAM_SUCCESS = 0,
    KEYSTREAM_INVALID_ARGUMENT = 1,
    KEYSTREAM_COUNTER_OVERFLOW = 2
};

/*
 * Public native backend interfaces.
 */
int rb_debug_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

int rb_debug_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

static size_t checks_passed = 0;

/*
 * Do not use assert(), since assertions can
 * be disabled by defining NDEBUG.
 */
static void check(
    int condition,
    const char *description
) {
    if (!condition) {
        fprintf(
            stderr,
            "FAILED: %s\n",
            description
        );

        exit(EXIT_FAILURE);
    }

    checks_passed++;
}

static void *allocate(size_t size) {
    void *buffer = malloc(size == 0 ? 1 : size);

    if (buffer == NULL) {
        fprintf(stderr, "Memory allocation failed.\n");
        exit(EXIT_FAILURE);
    }

    return buffer;
}

/*
 * Deterministic pseudo-random input.
 *
 * This is test data generation, not
 * cryptographically secure randomness.
 */
static uint32_t random_state =
    UINT32_C(0x12345678);

static uint32_t next_random(void) {
    uint32_t value = random_state;

    value ^= value << 13;
    value ^= value >> 17;
    value ^= value << 5;

    random_state = value;

    return value;
}

static void fill_random(
    uint8_t *buffer,
    size_t size
) {
    for (size_t i = 0; i < size; i++) {
        buffer[i] = (uint8_t)next_random();
    }
}

/*
 * Independent CommonCrypto reference.
 *
 * Each digest hashes exactly 64 bytes:
 *
 *   0-31: repeated key halves
 *  32-55: zero bytes
 *  56-63: big-endian counter
 */
static void reference_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t size
) {
    uint8_t message[64] = {0};
    uint8_t digest[CC_SHA1_DIGEST_LENGTH];

    memcpy(message, key, 8);
    memcpy(message + 8, key, 8);
    memcpy(message + 16, key + 8, 8);
    memcpy(message + 24, key + 8, 8);

    size_t block_count =
        size / BLOCK_SIZE
        + (size % BLOCK_SIZE != 0);

    size_t remaining = size;

    for (size_t i = 0; i < block_count; i++) {
        uint64_t counter =
            first_block + (uint64_t)i;

        for (size_t j = 0; j < 8; j++) {
            message[56 + j] = (uint8_t)(
                counter >> (56 - j * 8)
            );
        }

        if (
            CC_SHA1(
                message,
                (CC_LONG)sizeof(message),
                digest
            ) == NULL
        ) {
            fprintf(stderr, "Reference SHA-1 failed.\n");
            exit(EXIT_FAILURE);
        }

        size_t count =
            remaining < BLOCK_SIZE
                ? remaining
                : BLOCK_SIZE;

        memcpy(output, digest, count);

        output += count;
        remaining -= count;
    }
}

static void reference_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    reference_keystream(
        key,
        first_block,
        output,
        size
    );

    for (size_t i = 0; i < size; i++) {
        output[i] ^= input[i];
    }
}

/*
 * Established known-answer vectors.
 */
static void test_known_vectors(void) {
    const uint8_t key[16] = {
        0x00, 0x11, 0x22, 0x33,
        0x44, 0x55, 0x66, 0x77,
        0x88, 0x99, 0xAA, 0xBB,
        0xCC, 0xDD, 0xEE, 0xFF
    };

    const uint8_t expected_keystream[16] = {
        0xAA, 0x06, 0x66, 0x58,
        0xCE, 0xCA, 0x90, 0xCB,
        0xCB, 0x95, 0x8B, 0xA4,
        0x5F, 0xCA, 0x36, 0xCA
    };

    const uint8_t expected_ciphertext[32] = {
        0xAA, 0x07, 0x64, 0x5B,
        0xCA, 0xCF, 0x96, 0xCC,
        0xC3, 0x9C, 0x81, 0xAF,
        0x53, 0xC7, 0x38, 0xC5,
        0xBC, 0x0B, 0x2B, 0xB8,
        0x34, 0x1D, 0x39, 0x1A,
        0xE2, 0x3D, 0xC6, 0xD3,
        0xE6, 0xAC, 0xF9, 0x40
    };

    uint8_t output[32];
    uint8_t plaintext[32];

    for (size_t i = 0; i < sizeof(plaintext); i++) {
        plaintext[i] = (uint8_t)i;
    }

    check(
        rb_debug_keystream(
            key,
            0,
            output,
            16
        ) == KEYSTREAM_SUCCESS,
        "Known keystream status"
    );

    check(
        memcmp(
            output,
            expected_keystream,
            16
        ) == 0,
        "Known keystream bytes"
    );

    check(
        rb_debug_crypt(
            key,
            0,
            plaintext,
            output,
            sizeof(plaintext)
        ) == KEYSTREAM_SUCCESS,
        "Known ciphertext status"
    );

    check(
        memcmp(
            output,
            expected_ciphertext,
            sizeof(expected_ciphertext)
        ) == 0,
        "Known ciphertext bytes"
    );
}

/*
 * Validate one configuration using exact-sized
 * heap allocations so ASan can detect accesses
 * beyond the requested buffer boundaries.
 */
static void test_configuration(
    const uint8_t *key,
    uint64_t counter,
    size_t size
) {
    uint8_t *input = allocate(size);
    uint8_t *expected = allocate(size);
    uint8_t *output = allocate(size);
    uint8_t *in_place = allocate(size);

    fill_random(input, size);

    reference_keystream(
        key,
        counter,
        expected,
        size
    );

    check(
        rb_debug_keystream(
            key,
            counter,
            output,
            size
        ) == KEYSTREAM_SUCCESS,
        "Keystream generation status"
    );

    check(
        memcmp(output, expected, size) == 0,
        "Keystream reference comparison"
    );

    reference_crypt(
        key,
        counter,
        input,
        expected,
        size
    );

    check(
        rb_debug_crypt(
            key,
            counter,
            input,
            output,
            size
        ) == KEYSTREAM_SUCCESS,
        "Fused crypt status"
    );

    check(
        memcmp(output, expected, size) == 0,
        "Fused crypt reference comparison"
    );

    check(
        rb_debug_crypt(
            key,
            counter,
            output,
            in_place,
            size
        ) == KEYSTREAM_SUCCESS,
        "Round-trip status"
    );

    check(
        memcmp(in_place, input, size) == 0,
        "Round-trip comparison"
    );

    memcpy(in_place, input, size);

    check(
        rb_debug_crypt(
            key,
            counter,
            in_place,
            in_place,
            size
        ) == KEYSTREAM_SUCCESS,
        "In-place crypt status"
    );

    check(
        memcmp(in_place, expected, size) == 0,
        "In-place reference comparison"
    );

    free(in_place);
    free(output);
    free(expected);
    free(input);
}

/*
 * Test different keys, counter boundaries
 * and complete or partial blocks.
 */
static void test_configurations(void) {
    uint8_t keys[4][16] = {
        {
            0x00, 0x11, 0x22, 0x33,
            0x44, 0x55, 0x66, 0x77,
            0x88, 0x99, 0xAA, 0xBB,
            0xCC, 0xDD, 0xEE, 0xFF
        },
        {0},
        {0},
        {0}
    };

    memset(keys[2], 0xFF, 16);

    for (size_t i = 0; i < 16; i++) {
        keys[3][i] = (uint8_t)i;
    }

    const uint64_t counters[] = {
        UINT64_C(0),
        UINT64_C(1),
        UINT64_C(255),
        UINT64_C(256),
        UINT64_C(65535),
        UINT64_C(65536),
        UINT64_C(0xFFFFFFFF),
        UINT64_C(0x100000000),
        UINT64_MAX - UINT64_C(65535)
    };

    const size_t sizes[] = {
        0,
        1,
        2,
        15,
        16,
        17,
        31,
        32,
        33,
        63,
        64,
        65,
        1024,
        65536,
        DEFAULT_CHUNK_SIZE - 1,
        DEFAULT_CHUNK_SIZE,
        DEFAULT_CHUNK_SIZE + 1,
        512 * 1024
    };

    size_t configuration_count = 0;

    for (size_t k = 0; k < 4; k++) {
        for (
            size_t c = 0;
            c < sizeof(counters) / sizeof(counters[0]);
            c++
        ) {
            for (
                size_t s = 0;
                s < sizeof(sizes) / sizeof(sizes[0]);
                s++
            ) {
                test_configuration(
                    keys[k],
                    counters[c],
                    sizes[s]
                );

                configuration_count++;
            }
        }
    }

    printf(
        "Configurations tested: %zu\n",
        configuration_count
    );
}

/*
 * Direct native argument validation.
 */
static void test_error_paths(void) {
    uint8_t key[16] = {0};
    uint8_t input[32] = {0};
    uint8_t output[32];

    memset(output, 0xA5, sizeof(output));

    check(
        rb_debug_keystream(
            NULL, 0, output, 16
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Keystream null key"
    );

    check(
        rb_debug_keystream(
            key, 0, NULL, 16
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Keystream null output"
    );

    check(
        rb_debug_keystream(
            key, 0, NULL, 0
        ) == KEYSTREAM_SUCCESS,
        "Keystream zero length"
    );

    check(
        rb_debug_keystream(
            NULL, 0, NULL, 0
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Keystream zero length with null key"
    );

    check(
        rb_debug_keystream(
            key, UINT64_MAX, output, 17
        ) == KEYSTREAM_COUNTER_OVERFLOW,
        "Keystream counter overflow"
    );

    check(
        rb_debug_crypt(
            NULL, 0, input, output, 16
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Crypt null key"
    );

    check(
        rb_debug_crypt(
            key, 0, NULL, output, 16
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Crypt null input"
    );

    check(
        rb_debug_crypt(
            key, 0, input, NULL, 16
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Crypt null output"
    );

    check(
        rb_debug_crypt(
            key, 0, NULL, NULL, 0
        ) == KEYSTREAM_SUCCESS,
        "Crypt zero length"
    );

    check(
        rb_debug_crypt(
            NULL, 0, NULL, NULL, 0
        ) == KEYSTREAM_INVALID_ARGUMENT,
        "Crypt zero length with null key"
    );

    check(
        rb_debug_crypt(
            key, UINT64_MAX, input, output, 17
        ) == KEYSTREAM_COUNTER_OVERFLOW,
        "Crypt counter overflow"
    );

    /*
     * Rejected requests must not modify output.
     */
    for (size_t i = 0; i < sizeof(output); i++) {
        check(
            output[i] == 0xA5,
            "Rejected request modified output"
        );
    }

    /*
     * The maximum counter remains valid for
     * a single complete or partial block.
     */
    test_configuration(key, UINT64_MAX, 1);
    test_configuration(key, UINT64_MAX, 15);
    test_configuration(key, UINT64_MAX, 16);

    /*
     * Two blocks ending at UINT64_MAX.
     */
    test_configuration(
        key,
        UINT64_MAX - 1,
        32
    );
}

/*
 * Test deliberately unaligned key, input
 * and output addresses.
 */
static void test_unaligned_buffers(void) {
    const size_t sizes[] = {
        1, 15, 16, 17, 31, 32, 33, 1024
    };

    size_t configuration_count = 0;

    for (size_t offset = 1; offset < 16; offset++) {
        for (
            size_t s = 0;
            s < sizeof(sizes) / sizeof(sizes[0]);
            s++
        ) {
            size_t size = sizes[s];

            uint8_t *key_base =
                allocate(16 + offset);

            uint8_t *input_base =
                allocate(size + offset);

            uint8_t *output_base =
                allocate(size + offset);

            uint8_t *expected = allocate(size);

            uint8_t *key = key_base + offset;
            uint8_t *input = input_base + offset;
            uint8_t *output = output_base + offset;

            fill_random(key, 16);
            fill_random(input, size);

            memset(output_base, 0xA5, offset);

            reference_crypt(
                key,
                12345,
                input,
                expected,
                size
            );

            check(
                rb_debug_crypt(
                    key,
                    12345,
                    input,
                    output,
                    size
                ) == KEYSTREAM_SUCCESS,
                "Unaligned crypt status"
            );

            check(
                memcmp(output, expected, size) == 0,
                "Unaligned reference comparison"
            );

            for (size_t i = 0; i < offset; i++) {
                check(
                    output_base[i] == 0xA5,
                    "Unaligned output prefix modified"
                );
            }

            free(expected);
            free(output_base);
            free(input_base);
            free(key_base);

            configuration_count++;
        }
    }

    printf(
        "Unaligned configurations tested: %zu\n",
        configuration_count
    );
}

/*
 * Verify chunk independence.
 *
 * Splitting a request at a complete block
 * boundary must not change its output.
 */
static void test_chunk_independence(void) {
    const size_t size =
        DEFAULT_CHUNK_SIZE * 2 + 17;

    uint8_t key[16];

    uint8_t *input = allocate(size);
    uint8_t *whole = allocate(size);
    uint8_t *chunked = allocate(size);

    fill_random(key, sizeof(key));
    fill_random(input, size);

    const uint64_t first_block =
        UINT64_C(12345);

    check(
        rb_debug_crypt(
            key,
            first_block,
            input,
            whole,
            size
        ) == KEYSTREAM_SUCCESS,
        "Whole payload crypt status"
    );

    const size_t chunk_sizes[] = {
        16,
        64,
        1024,
        65536,
        DEFAULT_CHUNK_SIZE
    };

    for (
        size_t i = 0;
        i < sizeof(chunk_sizes) / sizeof(chunk_sizes[0]);
        i++
    ) {
        size_t offset = 0;

        while (offset < size) {
            size_t remaining = size - offset;

            size_t count =
                remaining < chunk_sizes[i]
                    ? remaining
                    : chunk_sizes[i];

            check(
                rb_debug_crypt(
                    key,
                    first_block + offset / BLOCK_SIZE,
                    input + offset,
                    chunked + offset,
                    count
                ) == KEYSTREAM_SUCCESS,
                "Chunked crypt status"
            );

            offset += count;
        }

        check(
            memcmp(whole, chunked, size) == 0,
            "Chunk independence comparison"
        );
    }

    free(chunked);
    free(whole);
    free(input);
}

/*
 * Deterministic randomized testing.
 */
static void test_randomized(void) {
    const size_t iterations = 1000;

    for (size_t i = 0; i < iterations; i++) {
        uint8_t key[16];

        fill_random(key, sizeof(key));

        uint64_t high = next_random();
        uint64_t low = next_random();

        uint64_t counter =
            (high << 32) | low;

        /*
         * Leave sufficient counter space for
         * the maximum generated buffer size.
         */
        counter &= UINT64_MAX >> 1;

        size_t size =
            (size_t)(next_random() % 8193);

        test_configuration(
            key,
            counter,
            size
        );
    }

    printf(
        "Randomized configurations tested: %zu\n",
        iterations
    );
}

int main(void) {
    printf("ROCK BAND DLC NATIVE SANITIZER TESTS\n");
    printf("Reference backend: CommonCrypto SHA-1\n\n");

    printf("Testing known-answer vectors...\n");
    test_known_vectors();

    printf("Testing native argument validation...\n");
    test_error_paths();

    printf("Testing cryptographic configurations...\n");
    test_configurations();

    printf("Testing unaligned buffers...\n");
    test_unaligned_buffers();

    printf("Testing chunk independence...\n");
    test_chunk_independence();

    printf("Testing randomized configurations...\n");
    test_randomized();

    printf("\nOVERALL RESULTS\n");
    printf("Checks passed: %zu\n", checks_passed);
    printf("All native tests passed.\n");
    printf("NATIVE SANITIZER TESTS COMPLETE\n");

    return EXIT_SUCCESS;
}
