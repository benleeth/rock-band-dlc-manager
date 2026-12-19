from functools import cache
from typing import Protocol

from rbmanager.crypto.fallback import PythonCryptoBackend


class CryptoBackend(Protocol):
    """Interface shared by debug package cryptographic backends."""

    @property
    def name(self) -> str:
        """Return the backend identifier."""
        ...

    @property
    def is_native(self) -> bool:
        """Return whether the backend uses native code."""
        ...

    def debug_keystream(
        self,
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        """Generate a debug package keystream."""
        ...

    def debug_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        """Encrypt or decrypt debug package data."""
        ...


class NativeCryptoBackend:
    """Adapter for the production native cryptographic extension."""

    def __init__(self) -> None:
        from rbmanager import _native_crypto

        self._module = _native_crypto
        self._name = _native_crypto.get_backend_name()

    @property
    def name(self) -> str:
        return self._name

    @property
    def is_native(self) -> bool:
        return True

    def debug_keystream(
        self,
        key: bytes,
        first_block: int,
        size: int,
    ) -> bytes:
        return self._module.debug_keystream(
            key,
            first_block,
            size,
        )

    def debug_crypt(
        self,
        key: bytes,
        first_block: int,
        data: bytes,
    ) -> bytes:
        return self._module.debug_crypt(
            key,
            first_block,
            data,
        )


def create_backend(
    *,
    prefer_native: bool = True,
) -> CryptoBackend:
    """Create the best available cryptographic backend."""

    if prefer_native:
        try:
            return NativeCryptoBackend()
        except ImportError:
            pass

    return PythonCryptoBackend()


@cache
def get_backend() -> CryptoBackend:
    """Return the application's default cryptographic backend."""

    return create_backend()
