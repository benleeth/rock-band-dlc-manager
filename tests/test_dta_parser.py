import pytest

from rbmanager.parsers.dta import DtaParseError, DtaParser


@pytest.fixture
def parser() -> DtaParser:
    return DtaParser()


def test_split_multiple_blocks(parser):
    content = """
    ('song_one' ('name' "Song One"))
    ('song_two' ('name' "Song Two"))
    """

    blocks = parser.split_blocks(content)

    assert len(blocks) == 2
    assert blocks[0] == """('song_one' ('name' "Song One"))"""
    assert blocks[1] == """('song_two' ('name' "Song Two"))"""


def test_parentheses_inside_string(parser):
    content = """('song_one' ('name' "Song (Live)"))"""

    assert parser.split_blocks(content) == [content]


def test_nested_blocks(parser):
    content = """
(
    'song_one'
    ('song'
        ('name' 'songs/song_one/song_one')
        ('tracks' (('drum' (0 1 2 3 4))))
    )
)
""".strip()

    assert parser.split_blocks(content) == [content]


def test_comments(parser):
    content = """
    ; Comment containing parentheses ()
    ('song_one' ('name' "Song One"))
    """

    assert len(parser.split_blocks(content)) == 1


def test_escaped_quotes(parser):
    content = r"""('song_one' ('name' "A \"Quoted\" Song"))"""

    assert parser.split_blocks(content) == [content]


def test_expression_preserved(parser):
    content = """('song_one' ('fake' {'==' $SONG_VERSION 0}))"""

    assert parser.split_blocks(content) == [content]


def test_unbalanced_parentheses(parser):
    with pytest.raises(DtaParseError):
        parser.split_blocks("('song_one'")


def test_unexpected_closing_parenthesis(parser):
    with pytest.raises(DtaParseError):
        parser.split_blocks("('song_one'))")


def test_unterminated_string(parser):
    with pytest.raises(DtaParseError):
        parser.split_blocks("""('song_one' "Song One)""")


@pytest.fixture
def sample_song() -> str:
    return """
(
    'test_song'
    ('name' "Test Song (Live)")
    ('artist' "Test Artist")
    (
        'song'
        ('name' 'songs/test_song/test_song')
        ('tracks' (('drum' (0 1 2 3 4))))
    )
    ('genre' 'rock')
    ('year_released' 1995)
    ('album_name' "Test Album")
    ('pack_name' "Test Pack 01")
    ('fake' {'==' $SONG_VERSION 0})
)
""".strip()


def test_parse_song(parser, sample_song):
    song = parser.parse_block(sample_song)

    assert song.identifier == "test_song"
    assert song.title == "Test Song (Live)"
    assert song.artist == "Test Artist"
    assert song.asset_path == "songs/test_song/test_song"
    assert song.year == 1995
    assert song.genre == "rock"
    assert song.album == "Test Album"
    assert song.pack_name == "Test Pack 01"


def test_preserve_original_metadata(parser, sample_song):
    song = parser.parse_block(sample_song)

    assert song.raw_dta == sample_song


def test_parse_multiple_songs(parser, sample_song):
    content = sample_song + "\n" + sample_song

    songs = parser.parse(content)

    assert len(songs) == 2


def test_missing_required_metadata(parser):
    content = """('test_song' ('name' "Test Song"))"""

    with pytest.raises(DtaParseError):
        parser.parse_block(content)


def test_optional_metadata(parser):
    content = """
    (
        'test_song'
        ('name' "Test Song")
        ('artist' "Test Artist")
        ('song' ('name' 'songs/test_song/test_song'))
    )
    """

    song = parser.parse_block(content.strip())

    assert song.year is None
    assert song.genre is None
    assert song.album is None
    assert song.pack_name is None


def test_utf8_encoding(parser, tmp_path):
    path = tmp_path / "songs.dta"
    content = "('test_song' ('name' \"Café\"))"

    path.write_bytes(content.encode("utf-8"))

    decoded, encoding = parser.read_content(path)

    assert decoded == content
    assert encoding == "utf-8"


def test_cp1252_encoding(parser, tmp_path):
    path = tmp_path / "songs.dta"
    content = "('test_song' ('name' \"Don’t Stop\"))"

    path.write_bytes(content.encode("cp1252"))

    decoded, encoding = parser.read_content(path)

    assert decoded == content
    assert encoding == "cp1252"
