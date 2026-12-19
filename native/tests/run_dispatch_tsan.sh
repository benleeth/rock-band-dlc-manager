#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

CC="${CC:-clang}"

BUILD_DIR="native/build/tsan"

mkdir -p "$BUILD_DIR"

export TSAN_OPTIONS="halt_on_error=1:exitcode=66"

passed=0
total=0

common_flags=(
    -g
    -std=c11
    -Wall
    -Wextra
    -Werror
    -pedantic
    -pthread
    -fsanitize=thread
    -fno-omit-frame-pointer
    -I native/include
)

dispatch_sources=(
    native/src/cpu_features.c
    native/src/backend_selector.c
    native/src/dispatch.c
    native/src/crypto.c
)

build_and_test() {
    local optimization="$1"
    local backend="$2"

    local prefix="${BUILD_DIR}/${backend}_${optimization}"

    local backend_flags=()
    local objects=()

    printf '\n========================================\n'
    printf 'Backend: %s | Optimization: -%s\n' \
        "$backend" "$optimization"
    printf '========================================\n'

    "$CC" \
        "-${optimization}" \
        "${common_flags[@]}" \
        -c native/src/scalar.c \
        -o "${prefix}_scalar.o"

    objects+=("${prefix}_scalar.o")

    if [[ "$backend" == "arm64" ]]; then
        backend_flags+=(-DRB_ENABLE_ARM64=1)

        "$CC" \
            "-${optimization}" \
            "${common_flags[@]}" \
            -march=armv8-a+crypto \
            -c native/src/arm64.c \
            -o "${prefix}_arm64.o"

        objects+=("${prefix}_arm64.o")
    fi

    printf '\nBuilding ThreadSanitizer regression...\n'

    "$CC" \
        "-${optimization}" \
        "${common_flags[@]}" \
        ${backend_flags[@]+"${backend_flags[@]}"} \
        "${dispatch_sources[@]}" \
        native/tests/test_concurrent_dispatch.c \
        "${objects[@]}" \
        -o "${prefix}_concurrent"

    total=$((total + 1))

    "${prefix}_concurrent"

    passed=$((passed + 1))
}

printf 'ROCK BAND DLC PRODUCTION THREADSANITIZER\n'

build_and_test O1 scalar
build_and_test O1 arm64
build_and_test O3 scalar
build_and_test O3 arm64

printf '\n========================================\n'
printf 'OVERALL RESULTS\n'
printf '========================================\n'
printf 'Test executions passed: %d/%d\n' "$passed" "$total"
printf 'All ThreadSanitizer regressions passed.\n'
printf 'PRODUCTION THREADSANITIZER COMPLETE\n'
