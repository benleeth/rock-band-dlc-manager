import json
import shutil
import subprocess
from pathlib import Path

from rbmanager.models.package import Package


class PkgLensError(RuntimeError):
    """Raised when a PkgLens operation fails."""


class PkgLens:
    def __init__(self, executable: str = "pkglens") -> None:
        resolved = shutil.which(executable)

        if resolved is None:
            raise PkgLensError(f"PkgLens executable not found: {executable}")

        self.executable = Path(resolved)

    def run(self, *args: str) -> str:
        """Execute a PkgLens command."""

        result = subprocess.run(
            [str(self.executable), *args],
            capture_output=True,
            text=True,
            check=False,
        )

        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip() or "Unknown error"

            raise PkgLensError(f"PkgLens exited with code {result.returncode}: {message}")

        return result.stdout

    def info(self, path: Path) -> Package:
        """Retrieve package metadata."""

        if not path.is_file():
            raise FileNotFoundError(path)

        output = self.run("info", str(path), "--json")

        try:
            data = json.loads(output)

            return Package(
                path=path,
                content_id=data["contentId"]["raw"],
                title_id=data["contentId"]["titleId"],
                title=data["sfo"]["title"],
                platform=data["platform"],
                finalization=data["finalization"],
                content_type=data["metadata"]["contentType"],
                drm_type=data["metadata"]["drmType"],
                total_size=data["totalSize"],
                file_count=data["fileCount"],
                directory_count=data["directoryCount"],
                install_directory=data["metadata"].get("installDirectory"),
            )

        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise PkgLensError("Invalid or unsupported package metadata") from exc

    def extract(self, package: Path, destination: Path) -> Path:
        """Extract a package into a new directory."""

        if not package.is_file():
            raise FileNotFoundError(package)

        if destination.exists():
            raise FileExistsError(destination)

        destination.parent.mkdir(parents=True, exist_ok=True)

        self.run(
            "extract",
            str(package),
            "--out",
            str(destination),
        )

        if not destination.is_dir():
            raise PkgLensError("Extraction directory was not created")

        return destination

    def pack(
        self,
        source: Path,
        destination: Path,
        package: Package,
    ) -> Path:
        """Build a package using the original package metadata."""

        if not source.is_dir():
            raise NotADirectoryError(source)

        if destination.exists():
            raise FileExistsError(destination)

        destination.parent.mkdir(parents=True, exist_ok=True)

        args = [
            "pack",
            str(source),
            "--out",
            str(destination),
            "--content-id",
            package.content_id,
            "--content-type",
            package.content_type,
            "--drm-type",
            str(package.drm_type),
        ]

        if package.install_directory:
            args.extend(
                [
                    "--install-dir",
                    package.install_directory,
                ]
            )

        if package.is_debug:
            args.append("--debug")

        self.run(*args)

        if not destination.is_file():
            raise PkgLensError("Package file was not created")

        return destination

    def verify(self, path: Path) -> str:
        """Verify package integrity and return the verification report."""

        if not path.is_file():
            raise FileNotFoundError(path)

        return self.run("verify", str(path))
