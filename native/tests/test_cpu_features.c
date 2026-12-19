#include "rb_cpu_features.h"

#include <stdio.h>
#include <stdlib.h>


int main(void)
{
    const rb_cpu_features features =
        rb_detect_cpu_features();

    printf("ROCK BAND DLC CPU FEATURE DETECTION\n\n");

#if defined(__aarch64__) || defined(_M_ARM64)
    printf("Architecture: ARM64\n");
#elif defined(__x86_64__) || defined(_M_X64)
    printf("Architecture: x86-64\n");
#else
    printf("Architecture: Other\n");
#endif

    printf(
        "ARM64 SHA-1: %s\n",
        features.arm64_sha1 ? "Supported" : "Unavailable"
    );

    printf(
        "x86-64 AVX2: %s\n",
        features.x86_avx2 ? "Supported" : "Unavailable"
    );

    if (features.arm64_sha1 && features.x86_avx2) {
        fprintf(
            stderr,
            "Invalid architecture capability combination.\n"
        );

        return EXIT_FAILURE;
    }

    printf("\nCPU FEATURE DETECTION COMPLETE\n");

    return EXIT_SUCCESS;
}
