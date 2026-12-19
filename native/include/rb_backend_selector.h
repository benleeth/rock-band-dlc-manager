#ifndef RB_BACKEND_SELECTOR_H
#define RB_BACKEND_SELECTOR_H

#include "rb_crypto.h"
#include "rb_cpu_features.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool arm64;
    bool avx2;
} rb_available_backends;

/*
 * Select the best available backend supported by the CPU.
 *
 * The scalar backend is always available.
 * This function does not execute accelerated instructions.
 */
rb_crypto_backend rb_select_backend(
    rb_cpu_features features,
    rb_available_backends available
);

#ifdef __cplusplus
}
#endif

#endif
