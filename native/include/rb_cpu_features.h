#ifndef RB_CPU_FEATURES_H
#define RB_CPU_FEATURES_H

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool arm64_sha1;
    bool x86_avx2;
} rb_cpu_features;

/*
 * Detect processor and operating-system capabilities.
 *
 * Unsupported or unrecognized capabilities are reported
 * as false.
 *
 * This function does not execute accelerated cryptographic
 * instructions and does not modify global state.
 */
rb_cpu_features rb_detect_cpu_features(void);

#ifdef __cplusplus
}
#endif

#endif
