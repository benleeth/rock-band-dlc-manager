#define PY_SSIZE_T_CLEAN
#define Py_LIMITED_API 0x030C0000

#include <Python.h>

#include <stdint.h>

#include "rb_crypto.h"


static int validate_key(PyObject *object, const uint8_t **key)
{
    if (!PyBytes_Check(object)) {
        PyErr_SetString(
            PyExc_TypeError,
            "key must be bytes"
        );

        return -1;
    }

    if (PyBytes_Size(object) != RB_CRYPTO_KEY_SIZE) {
        PyErr_SetString(
            PyExc_ValueError,
            "key must contain exactly 16 bytes"
        );

        return -1;
    }

    *key = (const uint8_t *)PyBytes_AsString(object);

    return *key == NULL ? -1 : 0;
}


static int validate_counter(
    PyObject *object,
    uint64_t *counter
)
{
    unsigned long long value;

    if (!PyLong_Check(object) || PyBool_Check(object)) {
        PyErr_SetString(
            PyExc_TypeError,
            "first_block must be an integer"
        );

        return -1;
    }

    value = PyLong_AsUnsignedLongLong(object);

    if (PyErr_Occurred()) {
        return -1;
    }

    *counter = (uint64_t)value;

    return 0;
}


static int validate_size(
    PyObject *object,
    Py_ssize_t *size
)
{
    if (!PyLong_Check(object) || PyBool_Check(object)) {
        PyErr_SetString(
            PyExc_TypeError,
            "size must be an integer"
        );

        return -1;
    }

    *size = PyLong_AsSsize_t(object);

    if (*size == -1 && PyErr_Occurred()) {
        return -1;
    }

    if (*size < 0) {
        PyErr_SetString(
            PyExc_ValueError,
            "size must not be negative"
        );

        return -1;
    }

    return 0;
}


static int validate_counter_range(
    uint64_t first_block,
    Py_ssize_t size
)
{
    uint64_t block_count;

    if (size == 0) {
        return 0;
    }

    block_count =
        (uint64_t)size / RB_CRYPTO_BLOCK_SIZE;

    if ((uint64_t)size % RB_CRYPTO_BLOCK_SIZE != 0) {
        block_count++;
    }

    if (block_count - 1 > UINT64_MAX - first_block) {
        PyErr_SetString(
            PyExc_OverflowError,
            "cryptographic counter range exceeds uint64"
        );

        return -1;
    }

    return 0;
}


static PyObject *translate_native_error(int status)
{
    switch (status) {
        case RB_CRYPTO_INVALID_ARGUMENT:
            PyErr_SetString(
                PyExc_ValueError,
                "native cryptographic operation received "
                "an invalid argument"
            );
            break;

        case RB_CRYPTO_COUNTER_OVERFLOW:
            PyErr_SetString(
                PyExc_OverflowError,
                "cryptographic counter range exceeds uint64"
            );
            break;

        default:
            PyErr_Format(
                PyExc_RuntimeError,
                "native cryptographic operation failed "
                "with status %d",
                status
            );
            break;
    }

    return NULL;
}


static PyObject *py_get_backend_name(
    PyObject *self,
    PyObject *unused
)
{
    (void)self;
    (void)unused;

    return PyUnicode_FromString(
        rb_crypto_get_backend_name()
    );
}


static PyObject *py_debug_keystream(
    PyObject *self,
    PyObject *args
)
{
    PyObject *key_object;
    PyObject *counter_object;
    PyObject *size_object;
    PyObject *result;

    const uint8_t *key;
    uint8_t *output;

    uint64_t first_block;
    Py_ssize_t size;

    int status;

    (void)self;

    if (!PyArg_ParseTuple(
            args,
            "OOO:debug_keystream",
            &key_object,
            &counter_object,
            &size_object
        )) {
        return NULL;
    }

    if (validate_key(key_object, &key) < 0 ||
        validate_counter(counter_object, &first_block) < 0 ||
        validate_size(size_object, &size) < 0 ||
        validate_counter_range(first_block, size) < 0) {
        return NULL;
    }

    result = PyBytes_FromStringAndSize(NULL, size);

    if (result == NULL) {
        return NULL;
    }

    output = (uint8_t *)PyBytes_AsString(result);

    if (output == NULL) {
        Py_DECREF(result);
        return NULL;
    }

    Py_BEGIN_ALLOW_THREADS

    status = rb_debug_keystream(
        key,
        first_block,
        output,
        (size_t)size
    );

    Py_END_ALLOW_THREADS

    if (status != RB_CRYPTO_OK) {
        Py_DECREF(result);

        return translate_native_error(status);
    }

    return result;
}


static PyObject *py_debug_crypt(
    PyObject *self,
    PyObject *args
)
{
    PyObject *key_object;
    PyObject *counter_object;
    PyObject *data_object;
    PyObject *result;

    const uint8_t *key;
    const uint8_t *input;
    uint8_t *output;

    uint64_t first_block;
    Py_ssize_t size;

    int status;

    (void)self;

    if (!PyArg_ParseTuple(
            args,
            "OOO:debug_crypt",
            &key_object,
            &counter_object,
            &data_object
        )) {
        return NULL;
    }

    if (validate_key(key_object, &key) < 0 ||
        validate_counter(counter_object, &first_block) < 0) {
        return NULL;
    }

    if (!PyBytes_Check(data_object)) {
        PyErr_SetString(
            PyExc_TypeError,
            "data must be bytes"
        );

        return NULL;
    }

    size = PyBytes_Size(data_object);

    if (size < 0) {
        return NULL;
    }

    if (validate_counter_range(first_block, size) < 0) {
        return NULL;
    }

    input = (const uint8_t *)PyBytes_AsString(data_object);

    if (input == NULL) {
        return NULL;
    }

    result = PyBytes_FromStringAndSize(NULL, size);

    if (result == NULL) {
        return NULL;
    }

    output = (uint8_t *)PyBytes_AsString(result);

    if (output == NULL) {
        Py_DECREF(result);
        return NULL;
    }

    Py_BEGIN_ALLOW_THREADS

    status = rb_debug_crypt(
        key,
        first_block,
        input,
        output,
        (size_t)size
    );

    Py_END_ALLOW_THREADS

    if (status != RB_CRYPTO_OK) {
        Py_DECREF(result);

        return translate_native_error(status);
    }

    return result;
}


static PyMethodDef module_methods[] = {
    {
        "get_backend_name",
        py_get_backend_name,
        METH_NOARGS,
        "Return the selected native cryptographic backend."
    },
    {
        "debug_keystream",
        py_debug_keystream,
        METH_VARARGS,
        "Generate a PS3 debug package keystream."
    },
    {
        "debug_crypt",
        py_debug_crypt,
        METH_VARARGS,
        "Encrypt or decrypt PS3 debug package data."
    },
    {NULL, NULL, 0, NULL}
};


static struct PyModuleDef module_definition = {
    PyModuleDef_HEAD_INIT,
    "_native_crypto",
    "Native cryptographic acceleration for "
    "Rock Band DLC Manager.",
    -1,
    module_methods,
    NULL,
    NULL,
    NULL,
    NULL
};


PyMODINIT_FUNC PyInit__native_crypto(void)
{
    return PyModule_Create(&module_definition);
}
