#include "rb_crypto.h"

#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define THREAD_COUNT 16u
#define ITERATIONS 1000u
#define BUFFER_SIZE 4096u

typedef struct {
    pthread_mutex_t mutex;
    pthread_cond_t condition;
    size_t ready;
    bool released;
} StartGate;

typedef struct {
    size_t id;
    StartGate *gate;
    rb_crypto_backend backend;
    const char *backend_name;
    size_t completed;
    bool passed;
} ThreadContext;


static void require_success(int status)
{
    if (status != 0) {
        fprintf(
            stderr,
            "Thread synchronization failed: %d\n",
            status
        );

        abort();
    }
}


static void wait_for_start(StartGate *gate)
{
    require_success(
        pthread_mutex_lock(&gate->mutex)
    );

    gate->ready++;

    require_success(
        pthread_cond_broadcast(&gate->condition)
    );

    while (!gate->released) {
        require_success(
            pthread_cond_wait(
                &gate->condition,
                &gate->mutex
            )
        );
    }

    require_success(
        pthread_mutex_unlock(&gate->mutex)
    );
}


static void *run_worker(void *argument)
{
    ThreadContext *context = argument;

    uint8_t key[RB_CRYPTO_KEY_SIZE];
    uint8_t plaintext[BUFFER_SIZE];
    uint8_t ciphertext[BUFFER_SIZE];
    uint8_t recovered[BUFFER_SIZE];
    uint8_t keystream[BUFFER_SIZE];

    context->passed = false;

    /*
     * Prepare thread-specific input without touching
     * the native crypto library.
     */
    for (size_t i = 0; i < sizeof(key); i++) {
        key[i] = (uint8_t)(
            context->id * 17u + i * 13u
        );
    }

    /*
     * All workers must reach this gate before any
     * worker initializes the dispatch layer.
     */
    wait_for_start(context->gate);

    context->backend = rb_crypto_get_backend();
    context->backend_name = rb_crypto_get_backend_name();

    if (context->backend_name == NULL) {
        return NULL;
    }

    for (size_t iteration = 0;
         iteration < ITERATIONS;
         iteration++) {

        const uint64_t counter =
            ((uint64_t)context->id << 32) |
            ((uint64_t)iteration * 257u);

        for (size_t i = 0; i < BUFFER_SIZE; i++) {
            plaintext[i] = (uint8_t)(
                i * 31u +
                iteration * 7u +
                context->id * 19u
            );
        }

        /*
         * Verify that backend selection remains
         * stable throughout concurrent execution.
         */
        if (
            rb_crypto_get_backend() != context->backend ||
            rb_crypto_get_backend_name() !=
                context->backend_name
        ) {
            return NULL;
        }

        if (
            rb_debug_keystream(
                key,
                counter,
                keystream,
                sizeof(keystream)
            ) != RB_CRYPTO_OK
        ) {
            return NULL;
        }

        if (
            rb_debug_crypt(
                key,
                counter,
                plaintext,
                ciphertext,
                sizeof(ciphertext)
            ) != RB_CRYPTO_OK
        ) {
            return NULL;
        }

        /*
         * Compare fused crypt against independently
         * generated keystream plus XOR.
         */
        for (size_t i = 0; i < BUFFER_SIZE; i++) {
            const uint8_t expected =
                plaintext[i] ^ keystream[i];

            if (ciphertext[i] != expected) {
                return NULL;
            }
        }

        if (
            rb_debug_crypt(
                key,
                counter,
                ciphertext,
                recovered,
                sizeof(recovered)
            ) != RB_CRYPTO_OK
        ) {
            return NULL;
        }

        if (
            memcmp(
                plaintext,
                recovered,
                sizeof(plaintext)
            ) != 0
        ) {
            return NULL;
        }

        /*
         * Verify exact in-place decryption.
         */
        if (
            rb_debug_crypt(
                key,
                counter,
                ciphertext,
                ciphertext,
                sizeof(ciphertext)
            ) != RB_CRYPTO_OK
        ) {
            return NULL;
        }

        if (
            memcmp(
                plaintext,
                ciphertext,
                sizeof(plaintext)
            ) != 0
        ) {
            return NULL;
        }

        context->completed++;
    }

    context->passed = true;

    return NULL;
}


int main(void)
{
    pthread_t threads[THREAD_COUNT];
    ThreadContext contexts[THREAD_COUNT] = {0};

    StartGate gate = {
        .mutex = PTHREAD_MUTEX_INITIALIZER,
        .condition = PTHREAD_COND_INITIALIZER,
        .ready = 0,
        .released = false
    };

    printf("ROCK BAND DLC CONCURRENT DISPATCH TESTS\n\n");
    printf("Worker threads: %u\n", THREAD_COUNT);
    printf("Iterations per thread: %u\n", ITERATIONS);
    printf("Buffer size: %u bytes\n\n", BUFFER_SIZE);

    /*
     * Do not query the selected backend here.
     * The workers must perform first initialization.
     */
    for (size_t i = 0; i < THREAD_COUNT; i++) {
        contexts[i].id = i;
        contexts[i].gate = &gate;

        require_success(
            pthread_create(
                &threads[i],
                NULL,
                run_worker,
                &contexts[i]
            )
        );
    }

    require_success(
        pthread_mutex_lock(&gate.mutex)
    );

    while (gate.ready < THREAD_COUNT) {
        require_success(
            pthread_cond_wait(
                &gate.condition,
                &gate.mutex
            )
        );
    }

    printf("All workers ready.\n");
    printf("Releasing concurrent initialization...\n\n");

    gate.released = true;

    require_success(
        pthread_cond_broadcast(&gate.condition)
    );

    require_success(
        pthread_mutex_unlock(&gate.mutex)
    );

    for (size_t i = 0; i < THREAD_COUNT; i++) {
        require_success(
            pthread_join(threads[i], NULL)
        );
    }

    require_success(
        pthread_cond_destroy(&gate.condition)
    );

    require_success(
        pthread_mutex_destroy(&gate.mutex)
    );

    const rb_crypto_backend expected_backend =
        contexts[0].backend;

    const char *expected_name =
        contexts[0].backend_name;

    size_t total_completed = 0;
    size_t passed_threads = 0;

    for (size_t i = 0; i < THREAD_COUNT; i++) {
        const ThreadContext *context = &contexts[i];

        const bool passed =
            context->passed &&
            context->completed == ITERATIONS &&
            context->backend == expected_backend &&
            context->backend_name == expected_name;

        printf(
            "Thread %02zu: %s (%zu iterations)\n",
            i + 1,
            passed ? "PASSED" : "FAILED",
            context->completed
        );

        total_completed += context->completed;

        if (passed) {
            passed_threads++;
        }
    }

    const size_t crypto_calls = total_completed * 4u;

    printf("\nOVERALL RESULTS\n");
    printf(
        "Selected backend: %s\n",
        expected_name != NULL ? expected_name : "unknown"
    );
    printf(
        "Threads passed: %zu/%u\n",
        passed_threads,
        THREAD_COUNT
    );
    printf(
        "Iterations completed: %zu\n",
        total_completed
    );
    printf(
        "Crypto calls completed: %zu\n",
        crypto_calls
    );

    if (passed_threads != THREAD_COUNT) {
        fprintf(stderr, "Concurrent dispatch tests failed.\n");
        return EXIT_FAILURE;
    }

    printf("Backend consistency: PASSED\n");
    printf("Concurrent cryptographic execution: PASSED\n");
    printf("All concurrent dispatch tests passed.\n");
    printf("CONCURRENT DISPATCH TESTS COMPLETE\n");

    return EXIT_SUCCESS;
}
