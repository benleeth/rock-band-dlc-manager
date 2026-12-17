import re
from pathlib import Path

from rbmanager.models.dta_document import DtaDocument
from rbmanager.models.song import Song


class DtaParseError(ValueError):
    """Raised when a DTA document contains invalid syntax."""


class DtaParser:
    def split_blocks(self, content: str) -> list[str]:
        """Extract top-level DTA blocks without modifying their contents."""

        blocks: list[str] = []

        depth = 0
        start = None
        quote = None
        escaped = False
        in_comment = False

        for index, char in enumerate(content):
            if in_comment:
                if char in "\r\n":
                    in_comment = False
                continue

            if quote is not None:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None

                continue

            if char == ";":
                in_comment = True
                continue

            if char in ("'", '"'):
                quote = char
                continue

            if char == "(":
                if depth == 0:
                    start = index

                depth += 1

            elif char == ")":
                depth -= 1

                if depth < 0:
                    raise DtaParseError(f"Unexpected closing parenthesis at position {index}")

                if depth == 0 and start is not None:
                    blocks.append(content[start : index + 1])
                    start = None

        if quote is not None:
            raise DtaParseError("Unterminated quoted value")

        if depth != 0:
            raise DtaParseError("Unbalanced parentheses")

        return blocks

    def read_blocks(
        self,
        path: Path,
        encoding: str | None = None,
    ) -> list[str]:
        """Read a DTA file and extract its top-level blocks."""

        if encoding is not None:
            content = path.read_bytes().decode(encoding)
        else:
            content, _ = self.read_content(path)

        return self.split_blocks(content)

    def read_content(self, path: Path) -> tuple[str, str]:
        """Read a DTA file and determine its encoding."""

        data = path.read_bytes()

        for encoding in ("utf-8", "cp1252"):
            try:
                return data.decode(encoding), encoding
            except UnicodeDecodeError:
                continue

        raise DtaParseError(f"Unsupported file encoding: {path}")

    def extract_identifier(self, block: str) -> str:
        """Extract the internal song identifier."""

        match = re.match(
            r"\(\s*(?:'([^']+)'|([^\s()]+))",
            block,
        )

        if not match:
            raise DtaParseError("Missing song identifier")

        return match.group(1) or match.group(2)

    def extract_field(
        self,
        block: str,
        field: str,
    ) -> str | None:
        """Extract a scalar metadata field."""

        pattern = (
            rf"\(\s*'?{re.escape(field)}'?\s+"
            r"""(?:"((?:\\.|[^"\\])*)"|'([^']*)'|([^\s()]+))"""
            r"\s*\)"
        )

        match = re.fullmatch(pattern, block.strip())

        if not match:
            return None

        return next(
            (value for value in match.groups() if value is not None),
            None,
        )

    def parse_block(self, block: str) -> Song:
        """Convert a raw DTA block into a Song object."""

        identifier = self.extract_identifier(block)
        fields = self.split_blocks(block[1:-1])

        def get_field(name: str) -> str | None:
            for field in fields:
                value = self.extract_field(field, name)

                if value is not None:
                    return value

            return None

        asset_path = None

        for field in fields:
            if re.match(r"\(\s*'?song'?\s", field):
                for child in self.split_blocks(field[1:-1]):
                    asset_path = self.extract_field(child, "name")

                    if asset_path is not None:
                        break

                break

        title = get_field("name")
        artist = get_field("artist")
        year = get_field("year_released")

        if title is None or artist is None or asset_path is None:
            raise DtaParseError(f"Missing required metadata for {identifier}")

        return Song(
            identifier=identifier,
            title=title,
            artist=artist,
            asset_path=asset_path,
            raw_dta=block,
            year=int(year) if year and year.isdigit() else None,
            genre=get_field("genre"),
            album=get_field("album_name"),
            pack_name=get_field("pack_name"),
        )

    def parse(self, content: str) -> list[Song]:
        """Parse a DTA document into Song objects."""

        return [self.parse_block(block) for block in self.split_blocks(content)]

    def parse_file(self, path: Path) -> list[Song]:
        """Read and parse a DTA file."""

        return list(self.parse_document(path).songs)

    def parse_document(self, path: Path) -> DtaDocument:
        """Read a DTA file while retaining its document metadata."""

        content, encoding = self.read_content(path)

        return DtaDocument(
            source=path,
            encoding=encoding,
            raw_content=content,
            songs=tuple(self.parse(content)),
        )
