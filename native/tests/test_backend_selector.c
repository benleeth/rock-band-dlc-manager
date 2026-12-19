#include "rb_backend_selector.h"

#include <stdio.h>
#include <stdlib.h>

typedef struct {
    rb_cpu_features features;
    rb_available_backends available;
    rb_crypto_backend expected;
} SelectionCase;

int main(void)
{
    const SelectionCase cases[] = {
        /* No hardware acceleration. */
        {{false, false}, {false, false}, RB_CRYPTO_BACKEND_SCALAR},
        {{false, false}, {true,  false}, RB_CRYPTO_BACKEND_SCALAR},
        {{false, false}, {false, true }, RB_CRYPTO_BACKEND_SCALAR},
        {{false, false}, {true,  true }, RB_CRYPTO_BACKEND_SCALAR},

        /* ARM64 SHA-1 support. */
        {{true, false}, {false, false}, RB_CRYPTO_BACKEND_SCALAR},
        {{true, false}, {true,  false}, RB_CRYPTO_BACKEND_ARM64},
        {{true, false}, {false, true }, RB_CRYPTO_BACKEND_SCALAR},
        {{true, false}, {true,  true }, RB_CRYPTO_BACKEND_ARM64},

        /* x86-64 AVX2 support. */
        {{false, true}, {false, false}, RB_CRYPTO_BACKEND_SCALAR},
        {{false, true}, {true,  false}, RB_CRYPTO_BACKEND_SCALAR},
        {{false, true}, {false, true }, RB_CRYPTO_BACKEND_AVX2},
        {{false, true}, {true,  true }, RB_CRYPTO_BACKEND_AVX2},

        /* Inconsistent hardware capabilities. */
        {{true, true}, {false, false}, RB_CRYPTO_BACKEND_SCALAR},
        {{true, true}, {true,  false}, RB_CRYPTO_BACKEND_SCALAR},
        {{true, true}, {false, true }, RB_CRYPTO_BACKEND_SCALAR},
        {{true, true}, {true,  true }, RB_CRYPTO_BACKEND_SCALAR},
    };

    const size_t case_count =
        sizeof(cases) / sizeof(cases[0]);

    printf("ROCK BAND DLC BACKEND SELECTION TESTS\n\n");

    for (size_t i = 0; i < case_count; i++) {
        const SelectionCase *test = &cases[i];

        const rb_crypto_backend actual = rb_select_backend(
            test->features,
            test->available
        );

        if (actual != test->expected) {
            fprintf(
                stderr,
                "Case %zu failed: expected %d, received %d\n",
                i + 1,
                (int)test->expected,
                (int)actual
            );

            return EXIT_FAILURE;
        }

        printf("Case %02zu: PASSED\n", i + 1);
    }

    printf("\nOVERALL RESULTS\n");
    printf("Checks passed: %zu/%zu\n", case_count, case_count);
    printf("All backend selection tests passed.\n");
    printf("BACKEND SELECTION TESTS COMPLETE\n");

    return EXIT_SUCCESS;
}
