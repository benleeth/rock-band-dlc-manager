#include "rb_cpu_features.h"
#include <stddef.h>

#if defined(__aarch64__) || defined(_M_ARM64)
#define RB_ARCH_ARM64 1
#elif defined(__x86_64__) || defined(_M_X64)
#define RB_ARCH_X86_64 1
#endif

#if defined(RB_ARCH_ARM64)

#if defined(__APPLE__)
#include <stddef.h>
#include <sys/sysctl.h>
#elif defined(__linux__)
#include <sys/auxv.h>
#include <asm/hwcap.h>
#elif defined(_WIN32)
#include <windows.h>
#endif

#elif defined(RB_ARCH_X86_64)

#include <stdint.h>

#if defined(_MSC_VER)
#include <intrin.h>
#elif defined(__GNUC__) || defined(__clang__)
#include <cpuid.h>
#endif

#endif


#if defined(RB_ARCH_ARM64)

static bool detect_arm64_sha1(void)
{
#if defined(__APPLE__)

    int supported = 0;
    size_t size = sizeof(supported);

    if (sysctlbyname(
            "hw.optional.arm.FEAT_SHA1",
            &supported,
            &size,
            NULL,
            0
        ) != 0) {
        return false;
    }

    return supported != 0;

#elif defined(__linux__) && defined(HWCAP_SHA1)

    return (getauxval(AT_HWCAP) & HWCAP_SHA1) != 0;

#elif defined(_WIN32) && \
      defined(PF_ARM_V8_CRYPTO_INSTRUCTIONS_AVAILABLE)

    return IsProcessorFeaturePresent(
        PF_ARM_V8_CRYPTO_INSTRUCTIONS_AVAILABLE
    ) != 0;

#else

    return false;

#endif
}

#endif


#if defined(RB_ARCH_X86_64)

#define RB_CPUID_XSAVE   (UINT32_C(1) << 26)
#define RB_CPUID_OSXSAVE (UINT32_C(1) << 27)
#define RB_CPUID_AVX     (UINT32_C(1) << 28)
#define RB_CPUID_AVX2    (UINT32_C(1) << 5)

#define RB_XCR0_XMM_YMM UINT64_C(0x06)


static bool detect_x86_avx2(void)
{
#if defined(_MSC_VER)

    int registers[4];

    __cpuid(registers, 0);

    if (registers[0] < 7) {
        return false;
    }

    __cpuidex(registers, 1, 0);

    const uint32_t features =
        (uint32_t)registers[2];

    const uint32_t required =
        RB_CPUID_XSAVE |
        RB_CPUID_OSXSAVE |
        RB_CPUID_AVX;

    if ((features & required) != required) {
        return false;
    }

    const uint64_t xcr0 = _xgetbv(0);

    if ((xcr0 & RB_XCR0_XMM_YMM) != RB_XCR0_XMM_YMM) {
        return false;
    }

    __cpuidex(registers, 7, 0);

    return ((uint32_t)registers[1] & RB_CPUID_AVX2) != 0;

#elif defined(__GNUC__) || defined(__clang__)

    unsigned int eax;
    unsigned int ebx;
    unsigned int ecx;
    unsigned int edx;

    if (__get_cpuid_max(0, NULL) < 7) {
        return false;
    }

    if (!__get_cpuid(1, &eax, &ebx, &ecx, &edx)) {
        return false;
    }

    const uint32_t required =
        RB_CPUID_XSAVE |
        RB_CPUID_OSXSAVE |
        RB_CPUID_AVX;

    if ((ecx & required) != required) {
        return false;
    }

    uint32_t xcr0_low;
    uint32_t xcr0_high;

    __asm__ volatile (
        "xgetbv"
        : "=a"(xcr0_low), "=d"(xcr0_high)
        : "c"(0)
    );

    const uint64_t xcr0 =
        ((uint64_t)xcr0_high << 32) | xcr0_low;

    if ((xcr0 & RB_XCR0_XMM_YMM) != RB_XCR0_XMM_YMM) {
        return false;
    }

    __cpuid_count(7, 0, eax, ebx, ecx, edx);

    return (ebx & RB_CPUID_AVX2) != 0;

#else

    return false;

#endif
}

#endif


rb_cpu_features rb_detect_cpu_features(void)
{
    rb_cpu_features features = {
        .arm64_sha1 = false,
        .x86_avx2 = false
    };

#if defined(RB_ARCH_ARM64)

    features.arm64_sha1 = detect_arm64_sha1();

#elif defined(RB_ARCH_X86_64)

    features.x86_avx2 = detect_x86_avx2();

#endif

    return features;
}
