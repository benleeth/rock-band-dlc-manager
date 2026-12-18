import shutil
import tempfile
from pathlib import Path

from rbmanager.models.workspace import Workspace


class WorkspaceError(RuntimeError):
    pass


class WorkspaceManager:
    PREFIX = "operation-"

    def __init__(self, root: Path):
        self.root = root.resolve()
        self._active: set[Path] = set()

    def create(self) -> Workspace:
        try:
            self.root.mkdir(
                parents=True,
                exist_ok=True,
            )

            directory = Path(
                tempfile.mkdtemp(
                    prefix=self.PREFIX,
                    dir=self.root,
                )
            )
        except OSError as exc:
            raise WorkspaceError("Unable to create operation workspace.") from exc

        self._active.add(directory)

        return Workspace(root=directory)

    def owns(self, workspace: Workspace) -> bool:
        return (
            workspace.root in self._active
            and workspace.root.parent == self.root
            and workspace.root.name.startswith(self.PREFIX)
        )

    def cleanup(self, workspace: Workspace) -> None:
        if not self.owns(workspace):
            raise WorkspaceError("Workspace is not owned by this manager.")

        directory = workspace.root

        if directory.is_symlink() or directory.is_junction():
            raise WorkspaceError("Workspace directory cannot be a symbolic link or junction.")

        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            if directory.exists() or directory.is_symlink() or directory.is_junction():
                raise WorkspaceError("Workspace cleanup was incomplete.") from None
        except OSError as exc:
            raise WorkspaceError("Unable to clean up operation workspace.") from exc

        self._active.remove(directory)
