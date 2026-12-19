#ifndef RB_CRYPTO_H
#define RB_CRYPTO_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define RB_CRYPTO_KEY_SIZE 16u
#define RB_CRYPTO_BLOCK_SIZE 16u

typedef enum {
    RB_CRYPTO_OK = 0,
    RB_CRYPTO_INVALID_ARGUMENT = 1,
    RB_CRYPTO_COUNTER_OVERFLOW = 2
} rb_crypto_status;

typedef enum {
    RB_CRYPTO_BACKEND_SCALAR = 0,
    RB_CRYPTO_BACKEND_ARM64 = 1,
    RB_CRYPTO_BACKEND_AVX2 = 2
} rb_crypto_backend;

/*
 * Generate the debug package keystream.
 *
 * key must reference exactly 16 readable bytes.
 * first_block identifies the initial 64-bit block counter.
 * output must reference at least output_size writable bytes.
 *
 * A zero-length request succeeds with a valid key,
 * even when output is NULL.
 *
 * Invalid arguments and counter overflow must be rejected
 * before modifying the output buffer.
 */
int rb_debug_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
);

/*
 * Encrypt or decrypt debug package data.
 *
 * key must reference exactly 16 readable bytes.
 * input must reference at least size readable bytes.
 * output must reference at least size writable bytes.
 *
 * Input and output may be identical for in-place processing
 * or completely disjoint.
 *
 * Partial buffer overlap is unsupported.
 * The key must not overlap the output buffer.
 *
 * A zero-length request succeeds with a valid key,
 * even when input and output are NULL.
 *
 * Invalid arguments and counter overflow must be rejected
 * before modifying the output buffer.
 */
int rb_debug_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
);

/*
 * Return the native backend selected by runtime dispatch.
 */
rb_crypto_backend rb_crypto_get_backend(void);

/*
 * Return the name of the selected native backend.
 *
 * The returned string has static storage duration
 * and must not be modified or freed.
 */
const char *rb_crypto_get_backend_name(void);

#ifdef __cplusplus
}
#endif

#endif /* RB_CRYPTO_H */
