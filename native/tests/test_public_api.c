#include "rb_crypto.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define REPEATED_CALLS 100000u


int main(void)
{
    printf("ROCK BAND DLC PUBLIC API TESTS\n\n");

    const rb_crypto_backend backend =
        rb_crypto_get_backend();

    const char *name =
        rb_crypto_get_backend_name();

    const char *expected_name;

    switch (backend) {
        case RB_CRYPTO_BACKEND_SCALAR:
            expected_name = "scalar";
            break;

        case RB_CRYPTO_BACKEND_ARM64:
            expected_name = "arm64";
            break;

        case RB_CRYPTO_BACKEND_AVX2:
            expected_name = "avx2";
            break;

        default:
            fprintf(stderr, "Unknown backend.\n");
            return EXIT_FAILURE;
    }

    if (
        name == NULL ||
        strcmp(name, expected_name) != 0
    ) {
        fprintf(stderr, "Backend name mismatch.\n");
        return EXIT_FAILURE;
    }

    printf("Selected backend: %s\n", name);
    printf("Backend reporting: PASSED\n");

    for (size_t i = 0; i < REPEATED_CALLS; i++) {
        if (
            rb_crypto_get_backend() != backend ||
            rb_crypto_get_backend_name() != name
        ) {
            fprintf(
                stderr,
                "Backend changed at iteration %zu.\n",
                i
            );

            return EXIT_FAILURE;
        }
    }

    printf(
        "Backend stability: %u calls passed\n",
        REPEATED_CALLS
    );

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

    const uint8_t plaintext[32] = {
        0x00, 0x01, 0x02, 0x03,
        0x04, 0x05, 0x06, 0x07,
        0x08, 0x09, 0x0A, 0x0B,
        0x0C, 0x0D, 0x0E, 0x0F,
        0x10, 0x11, 0x12, 0x13,
        0x14, 0x15, 0x16, 0x17,
        0x18, 0x19, 0x1A, 0x1B,
        0x1C, 0x1D, 0x1E, 0x1F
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

    int status = rb_debug_keystream(
        key,
        0,
        output,
        sizeof(expected_keystream)
    );

    if (
        status != RB_CRYPTO_OK ||
        memcmp(
            output,
            expected_keystream,
            sizeof(expected_keystream)
        ) != 0
    ) {
        fprintf(stderr, "Public keystream failed.\n");
        return EXIT_FAILURE;
    }

    printf("Public keystream: PASSED\n");

    status = rb_debug_crypt(
        key,
        0,
        plaintext,
        output,
        sizeof(plaintext)
    );

    if (
        status != RB_CRYPTO_OK ||
        memcmp(
            output,
            expected_ciphertext,
            sizeof(expected_ciphertext)
        ) != 0
    ) {
        fprintf(stderr, "Public fused crypt failed.\n");
        return EXIT_FAILURE;
    }

    printf("Public fused crypt: PASSED\n");

    status = rb_debug_crypt(
        key,
        0,
        output,
        output,
        sizeof(output)
    );

    if (
        status != RB_CRYPTO_OK ||
        memcmp(
            output,
            plaintext,
            sizeof(plaintext)
        ) != 0
    ) {
        fprintf(stderr, "In-place round-trip failed.\n");
        return EXIT_FAILURE;
    }

    printf("Public in-place round-trip: PASSED\n");

    if (
        rb_debug_keystream(NULL, 0, output, 16)
            != RB_CRYPTO_INVALID_ARGUMENT ||
        rb_debug_keystream(key, 0, NULL, 16)
            != RB_CRYPTO_INVALID_ARGUMENT ||
        rb_debug_crypt(key, 0, NULL, output, 16)
            != RB_CRYPTO_INVALID_ARGUMENT ||
        rb_debug_crypt(key, 0, plaintext, NULL, 16)
            != RB_CRYPTO_INVALID_ARGUMENT
    ) {
        fprintf(stderr, "Argument validation failed.\n");
        return EXIT_FAILURE;
    }

    printf("Public argument validation: PASSED\n");

    if (
        rb_debug_keystream(key, 0, NULL, 0)
            != RB_CRYPTO_OK ||
        rb_debug_crypt(key, 0, NULL, NULL, 0)
            != RB_CRYPTO_OK
    ) {
        fprintf(stderr, "Zero-length operation failed.\n");
        return EXIT_FAILURE;
    }

    printf("Public zero-length operations: PASSED\n");

    memset(output, 0xA5, sizeof(output));

    if (
        rb_debug_keystream(
            key, UINT64_MAX, output, 17
        ) != RB_CRYPTO_COUNTER_OVERFLOW ||
        rb_debug_crypt(
            key, UINT64_MAX, plaintext, output, 17
        ) != RB_CRYPTO_COUNTER_OVERFLOW
    ) {
        fprintf(stderr, "Counter overflow test failed.\n");
        return EXIT_FAILURE;
    }

    for (size_t i = 0; i < sizeof(output); i++) {
        if (output[i] != 0xA5) {
            fprintf(
                stderr,
                "Output modified during failed operation.\n"
            );

            return EXIT_FAILURE;
        }
    }

    printf("Public counter overflow: PASSED\n");
    printf("Error-path output preservation: PASSED\n");

    printf("\nAll public API tests passed.\n");
    printf("PUBLIC API TESTS COMPLETE\n");

    return EXIT_SUCCESS;
}
