#include "rb_cpu_features.h"

#ifndef RB_TEST_ARM64_SHA1
#define RB_TEST_ARM64_SHA1 0
#endif

#ifndef RB_TEST_X86_AVX2
#define RB_TEST_X86_AVX2 0
#endif

rb_cpu_features rb_detect_cpu_features(void)
{
    const rb_cpu_features features = {
        .arm64_sha1 = RB_TEST_ARM64_SHA1 != 0,
        .x86_avx2 = RB_TEST_X86_AVX2 != 0
    };

    return features;
}
