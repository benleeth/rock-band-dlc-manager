#ifndef RB_DISPATCH_H
#define RB_DISPATCH_H

#include "rb_crypto_internal.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    rb_crypto_backend backend;
    const char *name;
    rb_keystream_fn keystream;
    rb_crypt_fn crypt;
} rb_dispatch_table;

/*
 * Return the initialized native dispatch table.
 *
 * Initialization is performed exactly once.
 * Concurrent calls are safe.
 * The returned table remains valid for the lifetime
 * of the loaded library and must not be modified.
 */
const rb_dispatch_table *rb_get_dispatch(void);

#ifdef __cplusplus
}
#endif

#endif
