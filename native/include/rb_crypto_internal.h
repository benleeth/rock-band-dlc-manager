#ifndef RB_CRYPTO_INTERNAL_H
#define RB_CRYPTO_INTERNAL_H

#include "rb_crypto.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef int (*rb_keystream_fn)(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

typedef int (*rb_crypt_fn)(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

/* Portable scalar backend. */

int rb_scalar_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

int rb_scalar_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

/* ARM64 hardware SHA-1 backend. */

int rb_arm64_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

int rb_arm64_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

/* x86-64 AVX2 backend. */

int rb_avx2_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

int rb_avx2_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

#ifdef __cplusplus
}
#endif

#endif /* RB_CRYPTO_INTERNAL_H */
