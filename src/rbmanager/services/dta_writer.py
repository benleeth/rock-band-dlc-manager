from collections.abc import Iterable
from pathlib import Path

from rbmanager.models.dta_document import DtaDocument


class DtaWriteError(ValueError):
    """Raised when a DTA document cannot be exported."""


class DtaWriter:
    def render(
        self,
        document: DtaDocument,
        selected_identifiers: Iterable[str],
    ) -> str:
        """Render a DTA document containing only selected songs."""

        selected = set(selected_identifiers)
        available = {song.identifier for song in document.songs}

        if not selected:
            raise DtaWriteError("No songs selected")

        unknown = selected - available

        if unknown:
            raise DtaWriteError(f"Unknown song identifiers: {', '.join(sorted(unknown))}")

        if selected == available:
            return document.raw_content

        content = document.raw_content
        parts: list[str] = []
        cursor = 0

        for song in document.songs:
            start = content.find(song.raw_dta, cursor)

            if start == -1:
                raise DtaWriteError(f"Unable to locate original block: {song.identifier}")

            end = start + len(song.raw_dta)

            parts.append(content[cursor:start])

            if song.identifier in selected:
                parts.append(content[start:end])

            cursor = end

        parts.append(content[cursor:])

        return "".join(parts)

    def write(
        self,
        document: DtaDocument,
        selected_identifiers: Iterable[str],
        destination: Path,
    ) -> Path:
        """Export selected songs using the original encoding."""

        if destination.resolve() == document.source.resolve():
            raise DtaWriteError("Cannot overwrite the source document")

        content = self.render(document, selected_identifiers)

        destination.parent.mkdir(parents=True, exist_ok=True)

        with destination.open("xb") as file:
            file.write(content.encode(document.encoding))

        return destination
