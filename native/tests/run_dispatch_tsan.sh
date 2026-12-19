#!/usr/bin/env bash

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

CC="${CC:-clang}"
ARCH="$(uname -m)"

case "$ARCH" in
    arm64|aarch64)
        ACCELERATED_BACKEND="arm64"
        ACCELERATED_FLAG="-march=armv8-a+crypto"
        ACCELERATED_DEFINE="-DRB_ENABLE_ARM64=1"
        ;;
    x86_64|amd64)
        ACCELERATED_BACKEND="avx2"
        ACCELERATED_FLAG="-mavx2"
        ACCELERATED_DEFINE="-DRB_ENABLE_AVX2=1"
        ;;
    *)
        printf 'Unsupported architecture: %s\n' "$ARCH" >&2
        exit 1
        ;;
esac

BUILD_DIR="native/build/tsan/${ARCH}"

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

    if [[ "$backend" == "$ACCELERATED_BACKEND" ]]; then
        backend_flags+=("$ACCELERATED_DEFINE")

        "$CC" \
            "-${optimization}" \
            "${common_flags[@]}" \
            "$ACCELERATED_FLAG" \
            -c "native/src/${backend}.c" \
            -o "${prefix}_${backend}.o"

        objects+=("${prefix}_${backend}.o")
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
printf 'Architecture: %s\n' "$ARCH"
printf 'Accelerated backend: %s\n' "$ACCELERATED_BACKEND"

build_and_test O1 scalar
build_and_test O1 "$ACCELERATED_BACKEND"
build_and_test O3 scalar
build_and_test O3 "$ACCELERATED_BACKEND"

printf '\n========================================\n'
printf 'OVERALL RESULTS\n'
printf '========================================\n'
printf 'Test executions passed: %d/%d\n' "$passed" "$total"
printf 'All ThreadSanitizer regressions passed.\n'
printf 'PRODUCTION THREADSANITIZER COMPLETE\n'
