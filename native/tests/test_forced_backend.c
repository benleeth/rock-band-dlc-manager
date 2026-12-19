#include "rb_crypto.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef RB_TEST_EXPECTED_BACKEND
#error "RB_TEST_EXPECTED_BACKEND must be defined."
#endif

int main(void)
{
    printf("ROCK BAND DLC FORCED BACKEND TEST\n\n");

    const char *expected = RB_TEST_EXPECTED_BACKEND;
    const char *actual = rb_crypto_get_backend_name();

    printf("Expected backend: %s\n", expected);
    printf("Selected backend: %s\n", actual);

    if (strcmp(expected, actual) != 0) {
        fprintf(stderr, "Backend selection mismatch.\n");
        return EXIT_FAILURE;
    }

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

    const uint8_t plaintext[16] = {0};
    uint8_t output[16];

    int status = rb_debug_keystream(
        key,
        0,
        output,
        sizeof(output)
    );

    if (
        status != RB_CRYPTO_OK ||
        memcmp(
            output,
            expected_keystream,
            sizeof(output)
        ) != 0
    ) {
        fprintf(stderr, "Keystream validation failed.\n");
        return EXIT_FAILURE;
    }

    printf("Keystream validation: PASSED\n");

    status = rb_debug_crypt(
        key,
        0,
        plaintext,
        output,
        sizeof(output)
    );

    if (
        status != RB_CRYPTO_OK ||
        memcmp(
            output,
            expected_keystream,
            sizeof(output)
        ) != 0
    ) {
        fprintf(stderr, "Fused crypt validation failed.\n");
        return EXIT_FAILURE;
    }

    printf("Fused crypt validation: PASSED\n");

    printf("\nFORCED BACKEND TEST PASSED\n");

    return EXIT_SUCCESS;
}
