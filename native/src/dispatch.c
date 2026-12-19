#include "rb_dispatch.h"
#include "rb_backend_selector.h"
#include "rb_cpu_features.h"

#include <stdlib.h>

#if defined(_WIN32)
#include <windows.h>
#else
#include <pthread.h>
#endif

#ifndef RB_ENABLE_ARM64
#define RB_ENABLE_ARM64 0
#endif

#ifndef RB_ENABLE_AVX2
#define RB_ENABLE_AVX2 0
#endif

static const rb_dispatch_table scalar_dispatch = {
    RB_CRYPTO_BACKEND_SCALAR,
    "scalar",
    rb_scalar_keystream,
    rb_scalar_crypt
};

#if RB_ENABLE_ARM64

static const rb_dispatch_table arm64_dispatch = {
    RB_CRYPTO_BACKEND_ARM64,
    "arm64",
    rb_arm64_keystream,
    rb_arm64_crypt
};

#endif

#if RB_ENABLE_AVX2

static const rb_dispatch_table avx2_dispatch = {
    RB_CRYPTO_BACKEND_AVX2,
    "avx2",
    rb_avx2_keystream,
    rb_avx2_crypt
};

#endif

static const rb_dispatch_table *selected_dispatch =
    &scalar_dispatch;


static void initialize_dispatch(void)
{
    const rb_cpu_features features =
        rb_detect_cpu_features();

    const rb_available_backends available = {
        RB_ENABLE_ARM64 != 0,
        RB_ENABLE_AVX2 != 0
    };

    const rb_crypto_backend backend =
        rb_select_backend(features, available);

    switch (backend) {

#if RB_ENABLE_ARM64
        case RB_CRYPTO_BACKEND_ARM64:
            selected_dispatch = &arm64_dispatch;
            break;
#endif

#if RB_ENABLE_AVX2
        case RB_CRYPTO_BACKEND_AVX2:
            selected_dispatch = &avx2_dispatch;
            break;
#endif

        default:
            selected_dispatch = &scalar_dispatch;
            break;
    }
}


#if defined(_WIN32)

static INIT_ONCE dispatch_once = INIT_ONCE_STATIC_INIT;

static BOOL CALLBACK initialize_dispatch_windows(
    PINIT_ONCE once,
    PVOID parameter,
    PVOID *context
) {
    (void)once;
    (void)parameter;
    (void)context;

    initialize_dispatch();

    return TRUE;
}

#else

static pthread_once_t dispatch_once = PTHREAD_ONCE_INIT;

#endif


const rb_dispatch_table *rb_get_dispatch(void)
{
#if defined(_WIN32)

    if (!InitOnceExecuteOnce(
            &dispatch_once,
            initialize_dispatch_windows,
            NULL,
            NULL
        )) {
        return &scalar_dispatch;
    }

#else

    if (pthread_once(
            &dispatch_once,
            initialize_dispatch
        ) != 0) {
        return &scalar_dispatch;
    }

#endif

    return selected_dispatch;
}
