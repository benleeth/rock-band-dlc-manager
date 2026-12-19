#include "rb_backend_selector.h"

rb_crypto_backend rb_select_backend(
    rb_cpu_features features,
    rb_available_backends available
) {
    /*
     * ARM64 and x86-64 capabilities are mutually
     * exclusive. Fall back safely if supplied with
     * an inconsistent capability combination.
     */
    if (features.arm64_sha1 && features.x86_avx2) {
        return RB_CRYPTO_BACKEND_SCALAR;
    }

    if (features.arm64_sha1 && available.arm64) {
        return RB_CRYPTO_BACKEND_ARM64;
    }

    if (features.x86_avx2 && available.avx2) {
        return RB_CRYPTO_BACKEND_AVX2;
    }

    return RB_CRYPTO_BACKEND_SCALAR;
}
