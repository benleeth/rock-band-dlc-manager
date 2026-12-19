#include "rb_dispatch.h"
#include "rb_backend_selector.h"
#include "rb_cpu_features.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef RB_ENABLE_ARM64
#define RB_ENABLE_ARM64 0
#endif

#ifndef RB_ENABLE_AVX2
#define RB_ENABLE_AVX2 0
#endif

#define REPEATED_CALLS 100000u


int main(void)
{
    printf("ROCK BAND DLC NATIVE DISPATCH TESTS\n\n");

    const rb_cpu_features features =
        rb_detect_cpu_features();

    const rb_available_backends available = {
        RB_ENABLE_ARM64 != 0,
        RB_ENABLE_AVX2 != 0
    };

    const rb_crypto_backend expected =
        rb_select_backend(features, available);

    const rb_dispatch_table *dispatch =
        rb_get_dispatch();

    if (dispatch == NULL) {
        fprintf(stderr, "Dispatch table is null.\n");
        return EXIT_FAILURE;
    }

    if (dispatch->backend != expected) {
        fprintf(
            stderr,
            "Backend mismatch: expected %d, received %d\n",
            (int)expected,
            (int)dispatch->backend
        );

        return EXIT_FAILURE;
    }

    if (
        dispatch->name == NULL ||
        dispatch->keystream == NULL ||
        dispatch->crypt == NULL
    ) {
        fprintf(stderr, "Incomplete dispatch table.\n");
        return EXIT_FAILURE;
    }

    printf("Selected backend: %s\n", dispatch->name);
    printf("Backend selection: PASSED\n");
    printf("Function pointer validation: PASSED\n");

    for (size_t i = 0; i < REPEATED_CALLS; i++) {
        if (rb_get_dispatch() != dispatch) {
            fprintf(
                stderr,
                "Dispatch table changed at iteration %zu.\n",
                i
            );

            return EXIT_FAILURE;
        }
    }

    printf(
        "Dispatch stability: %u calls passed\n",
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

    uint8_t output[16];

    int status = dispatch->keystream(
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
        fprintf(stderr, "Known-answer test failed.\n");
        return EXIT_FAILURE;
    }

    printf("Dispatched keystream: PASSED\n");

    const uint8_t plaintext[16] = {0};

    status = dispatch->crypt(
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
        fprintf(stderr, "Fused crypt test failed.\n");
        return EXIT_FAILURE;
    }

    printf("Dispatched fused crypt: PASSED\n");

    printf("\nAll dispatch tests passed.\n");
    printf("NATIVE DISPATCH TESTS COMPLETE\n");

    return EXIT_SUCCESS;
}
