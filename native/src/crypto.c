#include "rb_crypto.h"
#include "rb_dispatch.h"


int rb_debug_keystream(
    const uint8_t *key,
    uint64_t first_block,
    uint8_t *output,
    size_t output_size
) {
    const rb_dispatch_table *dispatch =
        rb_get_dispatch();

    return dispatch->keystream(
        key,
        first_block,
        output,
        output_size
    );
}


int rb_debug_crypt(
    const uint8_t *key,
    uint64_t first_block,
    const uint8_t *input,
    uint8_t *output,
    size_t size
) {
    const rb_dispatch_table *dispatch =
        rb_get_dispatch();

    return dispatch->crypt(
        key,
        first_block,
        input,
        output,
        size
    );
}


rb_crypto_backend rb_crypto_get_backend(void)
{
    return rb_get_dispatch()->backend;
}


const char *rb_crypto_get_backend_name(void)
{
    return rb_get_dispatch()->name;
}
