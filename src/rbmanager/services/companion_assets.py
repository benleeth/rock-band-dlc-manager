"""Optional source files found beside generated PS3 song assets."""

from pathlib import PurePosixPath


def companion_target(name: str) -> str | None:
    """Return the required PS3 sibling for a recognized extra file."""
    if not name.endswith((".milo_ps3.bak", "_keep.png")):
        return None
    parts = PurePosixPath(name).parts
    if len(parts) != 6 or parts[0] != "USRDIR" or parts[2] != "songs" or parts[4] != "gen":
        return None
    if parts[5] == parts[3] + ".milo_ps3.bak":
        return name.removesuffix(".bak")
    if parts[5] == parts[3] + "_keep.png":
        return name + "_ps3"
    return None
