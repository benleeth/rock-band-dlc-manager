#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

CC="${CC:-clang}"

mkdir -p native/build

passed=0
total=0

run_case() {
    local name="$1"
    local enable_arm64="$2"
    local detect_sha1="$3"
    local detect_avx2="$4"
    local expected="$5"

    local executable="native/build/test_forced_${name}"

    local objects=(
        native/build/scalar.o
    )

    if [[ "$enable_arm64" == "1" ]]; then
        objects+=(native/build/arm64.o)
    fi

    total=$((total + 1))

    printf '\n========================================\n'
    printf 'Case %02d: %s\n' "$total" "$name"
    printf '========================================\n'

    "$CC" \
        -O3 \
        -std=c11 \
        -Wall \
        -Wextra \
        -Werror \
        -pedantic \
        -pthread \
        -DRB_ENABLE_ARM64="$enable_arm64" \
        -DRB_TEST_ARM64_SHA1="$detect_sha1" \
        -DRB_TEST_X86_AVX2="$detect_avx2" \
        "-DRB_TEST_EXPECTED_BACKEND=\"$expected\"" \
        -I native/include \
        native/src/backend_selector.c \
        native/src/dispatch.c \
        native/src/crypto.c \
        native/tests/mock_cpu_features.c \
        native/tests/test_forced_backend.c \
        "${objects[@]}" \
        -o "$executable"

    "$executable"

    passed=$((passed + 1))
}

printf 'ROCK BAND DLC FORCED BACKEND TEST MATRIX\n'

run_case scalar_no_features  0 0 0 scalar
run_case scalar_sha1         0 1 0 scalar
run_case scalar_avx2         0 0 1 scalar
run_case scalar_inconsistent 0 1 1 scalar

run_case arm64_no_features   1 0 0 scalar
run_case arm64_sha1          1 1 0 arm64
run_case arm64_avx2          1 0 1 scalar
run_case arm64_inconsistent  1 1 1 scalar

printf '\n========================================\n'
printf 'OVERALL RESULTS\n'
printf '========================================\n'
printf 'Configurations passed: %d/%d\n' "$passed" "$total"
printf 'All forced backend tests passed.\n'
printf 'FORCED BACKEND TEST MATRIX COMPLETE\n'
