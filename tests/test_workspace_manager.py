from dataclasses import FrozenInstanceError

import pytest

from rbmanager.models.workspace import Workspace
from rbmanager.services.workspace_manager import (
    WorkspaceError,
    WorkspaceManager,
)


@pytest.fixture
def manager(tmp_path):
    return WorkspaceManager(tmp_path / "workspace")


def test_create_workspace(manager):
    workspace = manager.create()

    assert isinstance(workspace, Workspace)
    assert workspace.root.exists()
    assert workspace.root.is_dir()
    assert workspace.root.parent == manager.root


def test_create_missing_workspace_root(manager):
    assert not manager.root.exists()

    manager.create()

    assert manager.root.is_dir()


def test_accept_existing_workspace_root(manager):
    manager.root.mkdir()

    workspace = manager.create()

    assert workspace.root.is_dir()


def test_workspace_identifier(manager):
    workspace = manager.create()

    assert workspace.identifier == workspace.root.name
    assert workspace.identifier.startswith("operation-")


def test_workspace_paths(manager):
    workspace = manager.create()

    assert workspace.extracted == workspace.root / "extracted"
    assert workspace.curated == workspace.root / "curated"
    assert workspace.output == workspace.root / "output"


def test_child_directories_are_not_created(manager):
    workspace = manager.create()

    assert not workspace.extracted.exists()
    assert not workspace.curated.exists()
    assert not workspace.output.exists()
    assert list(workspace.root.iterdir()) == []


def test_workspace_is_immutable(manager):
    workspace = manager.create()

    with pytest.raises(FrozenInstanceError):
        workspace.root = manager.root


def test_workspace_root_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    from pathlib import Path

    manager = WorkspaceManager(Path("workspace"))
    workspace = manager.create()

    assert manager.root.is_absolute()
    assert workspace.root.is_absolute()


def test_create_unique_workspaces(manager):
    workspaces = [manager.create() for _ in range(10)]

    assert len({workspace.root for workspace in workspaces}) == 10

    assert all(workspace.root.is_dir() for workspace in workspaces)


def test_manager_owns_created_workspace(manager):
    workspace = manager.create()

    assert manager.owns(workspace)


def test_manager_does_not_own_unknown_workspace(manager):
    workspace = Workspace(root=manager.root / "operation-unknown")

    assert not manager.owns(workspace)


def test_manager_does_not_own_workspace_root(manager):
    manager.create()

    workspace = Workspace(root=manager.root)

    assert not manager.owns(workspace)


def test_manager_does_not_own_external_workspace(
    manager,
    tmp_path,
):
    workspace = Workspace(root=tmp_path / "operation-external")

    assert not manager.owns(workspace)


def test_manager_ownership_is_isolated(manager):
    workspace = manager.create()
    other = WorkspaceManager(manager.root)

    assert manager.owns(workspace)
    assert not other.owns(workspace)


def test_cleanup_empty_workspace(manager):
    workspace = manager.create()

    manager.cleanup(workspace)

    assert not workspace.root.exists()
    assert not manager.owns(workspace)


def test_cleanup_populated_workspace(manager):
    workspace = manager.create()

    nested = workspace.extracted / "songs" / "test"
    nested.mkdir(parents=True)

    (nested / "test.mogg").write_bytes(b"audio")
    (nested / "test.mid.edat").write_bytes(b"midi")

    workspace.output.mkdir()
    (workspace.output / "test.pkg").write_bytes(b"package")

    manager.cleanup(workspace)

    assert not workspace.root.exists()
    assert not manager.owns(workspace)


def test_cleanup_preserves_workspace_root(manager):
    workspace = manager.create()

    manager.cleanup(workspace)

    assert manager.root.is_dir()


def test_cleanup_preserves_other_workspaces(manager):
    first = manager.create()
    second = manager.create()

    manager.cleanup(first)

    assert not first.root.exists()
    assert second.root.is_dir()
    assert manager.owns(second)


def test_cleanup_preserves_unrelated_files(manager):
    workspace = manager.create()

    unrelated = manager.root / "existing.txt"
    unrelated.write_bytes(b"Existing contents")

    manager.cleanup(workspace)

    assert unrelated.read_bytes() == b"Existing contents"


def test_reject_cleanup_of_unknown_workspace(manager):
    manager.root.mkdir()

    directory = manager.root / "operation-unknown"
    directory.mkdir()

    workspace = Workspace(root=directory)

    with pytest.raises(
        WorkspaceError,
        match="not owned",
    ):
        manager.cleanup(workspace)

    assert directory.is_dir()


def test_reject_cleanup_of_workspace_root(manager):
    manager.create()

    workspace = Workspace(root=manager.root)

    with pytest.raises(WorkspaceError):
        manager.cleanup(workspace)

    assert manager.root.is_dir()


def test_reject_cleanup_of_external_directory(
    manager,
    tmp_path,
):
    directory = tmp_path / "external"
    directory.mkdir()

    workspace = Workspace(root=directory)

    with pytest.raises(WorkspaceError):
        manager.cleanup(workspace)

    assert directory.is_dir()


def test_reject_cleanup_by_another_manager(manager):
    workspace = manager.create()
    other = WorkspaceManager(manager.root)

    with pytest.raises(WorkspaceError):
        other.cleanup(workspace)

    assert workspace.root.is_dir()
    assert manager.owns(workspace)


def test_reject_repeated_cleanup(manager):
    workspace = manager.create()

    manager.cleanup(workspace)

    with pytest.raises(
        WorkspaceError,
        match="not owned",
    ):
        manager.cleanup(workspace)


def test_cleanup_already_missing_directory(manager):
    workspace = manager.create()
    workspace.root.rmdir()

    manager.cleanup(workspace)

    assert not manager.owns(workspace)


def test_reject_workspace_replaced_with_symlink(
    manager,
    tmp_path,
):
    workspace = manager.create()

    external = tmp_path / "external"
    external.mkdir()

    protected = external / "protected.txt"
    protected.write_bytes(b"Protected contents")

    workspace.root.rmdir()
    create_directory_symlink(workspace.root, external)

    with pytest.raises(
        WorkspaceError,
        match="symbolic link",
    ):
        manager.cleanup(workspace)

    assert workspace.root.is_symlink()
    assert protected.read_bytes() == b"Protected contents"
    assert manager.owns(workspace)


def test_cleanup_does_not_follow_nested_symlink(
    manager,
    tmp_path,
):
    workspace = manager.create()

    external = tmp_path / "external"
    external.mkdir()

    protected = external / "protected.txt"
    protected.write_bytes(b"Protected contents")

    link = workspace.root / "external-link"
    create_directory_symlink(link, external)

    manager.cleanup(workspace)

    assert not workspace.root.exists()
    assert protected.read_bytes() == b"Protected contents"


def test_reject_workspace_root_that_is_file(
    manager,
):
    manager.root.write_bytes(b"Not a directory")

    with pytest.raises(
        WorkspaceError,
        match="Unable to create",
    ):
        manager.create()

    assert manager.root.read_bytes() == b"Not a directory"


def test_handle_workspace_creation_failure(
    manager,
    monkeypatch,
):
    def fail(*args, **kwargs):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(
        "rbmanager.services.workspace_manager.tempfile.mkdtemp",
        fail,
    )

    with pytest.raises(
        WorkspaceError,
        match="Unable to create",
    ):
        manager.create()


def test_handle_workspace_cleanup_failure(
    manager,
    monkeypatch,
):
    workspace = manager.create()

    def fail(*args, **kwargs):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(
        "rbmanager.services.workspace_manager.shutil.rmtree",
        fail,
    )

    with pytest.raises(
        WorkspaceError,
        match="Unable to clean up",
    ):
        manager.cleanup(workspace)

    assert workspace.root.is_dir()
    assert manager.owns(workspace)


def test_detect_incomplete_cleanup(
    manager,
    monkeypatch,
):
    workspace = manager.create()

    def fail(*args, **kwargs):
        raise FileNotFoundError("Missing nested file")

    monkeypatch.setattr(
        "rbmanager.services.workspace_manager.shutil.rmtree",
        fail,
    )

    with pytest.raises(
        WorkspaceError,
        match="cleanup was incomplete",
    ):
        manager.cleanup(workspace)

    assert workspace.root.is_dir()
    assert manager.owns(workspace)


def create_directory_symlink(link, target):
    try:
        link.symlink_to(
            target,
            target_is_directory=True,
        )
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symbolic links unavailable: {exc}")
