from __future__ import annotations

import os
import platform

from setuptools import Extension, setup
from setuptools.command.build_ext import build_ext

NATIVE_INCLUDE = "native/include"

BASE_SOURCES = [
    "native/src/python_module.c",
    "native/src/scalar.c",
    "native/src/cpu_features.c",
    "native/src/backend_selector.c",
    "native/src/dispatch.c",
    "native/src/crypto.c",
]


class NativeBuildExt(build_ext):
    """Build native crypto with isolated architecture-specific flags."""

    def build_extension(self, ext: Extension) -> None:
        architecture = platform.machine().lower()
        compiler_type = self.compiler.compiler_type

        accelerated_source = None
        accelerated_flags = []
        macros = []

        if compiler_type == "msvc":
            common_flags = ["/O2"]
        else:
            common_flags = ["-O3", "-std=c11", "-pthread"]

        if architecture in {"arm64", "aarch64"}:
            if compiler_type != "msvc":
                accelerated_source = "native/src/arm64.c"
                accelerated_flags = ["-march=armv8-a+crypto"]
                macros.append(("RB_ENABLE_ARM64", "1"))

        elif architecture in {"x86_64", "amd64"}:
            accelerated_source = "native/src/avx2.c"

            if compiler_type == "msvc":
                accelerated_flags = ["/arch:AVX2"]
            else:
                accelerated_flags = ["-mavx2"]

            macros.append(("RB_ENABLE_AVX2", "1"))

        ext.define_macros = [
            *ext.define_macros,
            *macros,
        ]

        ext.extra_compile_args = [
            *ext.extra_compile_args,
            *common_flags,
        ]

        if compiler_type != "msvc":
            ext.extra_link_args = [
                *ext.extra_link_args,
                "-pthread",
            ]

        if accelerated_source is not None:
            objects = self.compiler.compile(
                [accelerated_source],
                output_dir=self.build_temp,
                include_dirs=ext.include_dirs,
                macros=ext.define_macros,
                extra_postargs=[
                    *common_flags,
                    *accelerated_flags,
                ],
                depends=ext.depends,
            )

            ext.extra_objects = [
                *ext.extra_objects,
                *objects,
            ]

        super().build_extension(ext)


native_extension = Extension(
    name="rbmanager._native_crypto",
    sources=BASE_SOURCES,
    include_dirs=[NATIVE_INCLUDE],
    depends=[
        "native/include/rb_crypto.h",
        "native/include/rb_crypto_internal.h",
        "native/include/rb_cpu_features.h",
        "native/include/rb_backend_selector.h",
        "native/include/rb_dispatch.h",
    ],
    py_limited_api=True,
    optional=True,
)


setup(
    ext_modules=(
        []
        if os.environ.get("RB_DISABLE_NATIVE") == "1"
        else [native_extension]
    ),
    cmdclass={
        "build_ext": NativeBuildExt,
    },
)
