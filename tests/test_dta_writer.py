import pytest

from rbmanager.parsers.dta import DtaParser
from rbmanager.services.dta_writer import DtaWriteError, DtaWriter


@pytest.fixture
def document(tmp_path):
    content = """
; Test DTA document

(
    'song_one'
    ('name' "Don’t Stop")
    ('artist' "Artist One")
    ('song' ('name' 'songs/song_one/song_one'))
)

; Second song

(
    'song_two'
    ('name' "Song Two")
    ('artist' "Artist Two")
    ('song' ('name' 'songs/song_two/song_two'))
)
"""

    path = tmp_path / "songs.dta"
    path.write_bytes(content.encode("cp1252"))

    return DtaParser().parse_document(path)


def test_document_metadata(document):
    assert document.song_count == 2
    assert document.encoding == "cp1252"


def test_render_selected_song(document):
    content = DtaWriter().render(document, ["song_one"])

    songs = DtaParser().parse(content)

    assert len(songs) == 1
    assert songs[0].identifier == "song_one"


def test_preserve_original_block(document):
    content = DtaWriter().render(document, ["song_one"])

    songs = DtaParser().parse(content)

    assert songs[0].raw_dta == document.songs[0].raw_dta


def test_preserve_comments(document):
    content = DtaWriter().render(document, ["song_one"])

    assert "; Test DTA document" in content


def test_select_all_preserves_document(document):
    content = DtaWriter().render(
        document,
        ["song_one", "song_two"],
    )

    assert content == document.raw_content


def test_empty_selection(document):
    with pytest.raises(DtaWriteError):
        DtaWriter().render(document, [])


def test_unknown_identifier(document):
    with pytest.raises(DtaWriteError):
        DtaWriter().render(document, ["missing_song"])


def test_write_preserves_encoding(document, tmp_path):
    destination = tmp_path / "filtered.dta"

    DtaWriter().write(document, ["song_one"], destination)

    result = DtaParser().parse_document(destination)

    assert result.encoding == document.encoding
    assert result.song_count == 1
    assert result.songs[0].title == "Don’t Stop"


def test_prevent_source_overwrite(document):
    with pytest.raises(DtaWriteError):
        DtaWriter().write(
            document,
            ["song_one"],
            document.source,
        )


def test_prevent_existing_file_overwrite(document, tmp_path):
    destination = tmp_path / "existing.dta"
    destination.write_text("Existing content")

    with pytest.raises(FileExistsError):
        DtaWriter().write(document, ["song_one"], destination)

    assert destination.read_text() == "Existing content"


def test_ascii_selection_from_cp1252_document(document, tmp_path):
    destination = tmp_path / "filtered.dta"
    writer = DtaWriter()
    selected = ["song_two"]

    writer.write(document, selected, destination)

    expected = writer.render(document, selected)

    assert destination.read_bytes() == expected.encode(document.encoding)
    assert destination.read_bytes().isascii()

    filtered = DtaParser().parse_document(destination)

    assert filtered.encoding == "utf-8"
    assert filtered.song_count == 1
    assert filtered.songs[0].identifier == "song_two"
