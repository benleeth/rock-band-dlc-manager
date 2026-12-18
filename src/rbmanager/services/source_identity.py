import os
import stat
from pathlib import Path
from typing import BinaryIO

from rbmanager.models.source_identity import SourceIdentity


class SourceIdentityError(RuntimeError):
    pass


class SourceIdentityService:
    @staticmethod
    def _from_stat(info: os.stat_result) -> SourceIdentity:
        if not stat.S_ISREG(info.st_mode):
            raise SourceIdentityError("Package source must be a regular file.")

        return SourceIdentity(
            device=info.st_dev,
            inode=info.st_ino,
            size=info.st_size,
            modified_ns=info.st_mtime_ns,
            changed_ns=info.st_ctime_ns,
        )

    def capture(self, stream: BinaryIO) -> SourceIdentity:
        try:
            info = os.fstat(stream.fileno())
        except (OSError, ValueError) as exc:
            raise SourceIdentityError("Unable to determine package source identity.") from exc

        return self._from_stat(info)

    def capture_path(self, path: Path) -> SourceIdentity:
        try:
            info = path.stat()
        except OSError as exc:
            raise SourceIdentityError(
                f"Unable to determine package source identity: {path}"
            ) from exc

        return self._from_stat(info)

    def verify(
        self,
        stream: BinaryIO,
        expected: SourceIdentity,
    ) -> None:
        if self.capture(stream) != expected:
            raise SourceIdentityError("Package source has changed since inspection.")

    def verify_path(
        self,
        path: Path,
        expected: SourceIdentity,
    ) -> None:
        if self.capture_path(path) != expected:
            raise SourceIdentityError("Package source path no longer matches the inspected file.")
