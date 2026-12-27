"""run_sync keeps the channel's singles and Shorts out of the album archive.

On 2026-12-26 the first sync of the current channel put 36 singles (one
visualizer per track) and 4 Shorts in the archive as if they were albums.
click-auto-editor uploads both with a description that opens with
'Band - “Track”'. Ten real albums have no ⟨FULL ALBUM⟩ tag in their title,
because it was shortened to 100 characters, so the title cannot tell them apart.
Lyric videos are one song too: their title carries ⟨LYRIC VIDEO⟩ where an album
has ⟨FULL ALBUM⟩ (2026-12-27).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import sync_youtube_to_db
from links_bio.models import Album, SimilarBand, Track

ALBUM = {
    "video_id": "album000001",
    # Shortened to fit 100 characters: no ⟨FULL ALBUM⟩ tag left.
    "title": "🇧🇷 Banda Uno - Un Disco Con Un Nombre Muy Largo (2022) • [Brutal Death Metal]",
    "description": (
        "🇧🇷 Banda Uno - Un Disco Con Un Nombre Muy Largo (2022) • [Brutal Death Metal]\n"
        "\n"
        "Tracklist:\n"
        "0:00 Primer Tema\n"
        "3:10 Segundo Tema"
    ),
    "published_at": "2026-12-20T10:00:00Z",
    "view_count": 10,
    "duration": "PT38M2S",
}
SINGLE = {
    "video_id": "single00001",
    "title": "🇭🇳 Banda Dos - Tema Suelto (2009) • [Grindcore]",
    "description": (
        "Banda Dos - “Tema Suelto”\n"
        "from the EP “Disco Dos” (2009)\n"
        "\n"
        "Country: Honduras\n"
        "Genre: Grindcore"
    ),
    "published_at": "2026-12-21T10:00:00Z",
    "view_count": 5,
    "duration": "PT3M5S",
}
SHORT = {
    "video_id": "short000001",
    "title": "🇺🇸 Banda Tres - Otro Tema (2013) • [Death Metal]",
    "description": (
        "Banda Tres - “Otro Tema”\n"
        "The full album is in the related video above the title.\n"
        "https://www.youtube.com/watch?v=album000001\n"
        "\n"
        "#deathmetal #metal"
    ),
    "published_at": "2026-12-22T10:00:00Z",
    "view_count": 50,
    "duration": "PT47S",
}


LYRIC_VIDEO = {
    "video_id": "lyric000001",
    "title": "🇭🇳 Banda Cuatro - Una Canción (2025) • [Grindcore] ⟨LYRIC VIDEO⟩",
    "description": (
        "Banda Cuatro • Una Canción • Grindcore 🇭🇳\n"
        "\n"
        "🎧 Listen & Download"
    ),
    "published_at": "2026-12-23T10:00:00Z",
    "view_count": 20,
    "duration": "PT4M1S",
}


@pytest.fixture
def db(monkeypatch):
    """An empty in-memory DB in place of reflex.db."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(sync_youtube_to_db, "engine", engine)
    return engine


def _sync(monkeypatch, videos, **kwargs):
    """run_sync with the channel's uploads replaced by `videos`."""
    monkeypatch.setitem(sync_youtube_to_db._yt, "client", None)
    monkeypatch.setattr(sync_youtube_to_db, "get_uploads_playlist_id", lambda: "UUchannel")
    monkeypatch.setattr(sync_youtube_to_db, "fetch_all_videos", lambda playlist_id, limit=None: videos)
    monkeypatch.setattr(sync_youtube_to_db, "load_playlist_cache", lambda path=None: {})
    sync_youtube_to_db.run_sync(youtube_client=object(), mark_featured=False, **kwargs)


def _add(engine, video, tracks=0, similar_bands=0):
    with Session(engine) as session:
        album = Album(
            band_name="Banda",
            album_title=video["title"],
            year=2020,
            country="",
            genre="",
            youtube_video_id=video["video_id"],
            description=video["description"],
        )
        session.add(album)
        session.flush()
        for number in range(1, tracks + 1):
            session.add(Track(album_id=album.id, track_number=number, track_name=f"Tema {number}"))
        for _ in range(similar_bands):
            session.add(SimilarBand(album_id=album.id, similar_band_name="Otra Banda"))
        session.commit()
        return album.id


def _video_ids(engine):
    with Session(engine) as session:
        return set(session.exec(select(Album.youtube_video_id)).all())


def _album_ids_with(engine, model):
    with Session(engine) as session:
        return set(session.exec(select(model.album_id)).all())


def test_a_sync_leaves_singles_and_shorts_out_and_keeps_an_album_whose_title_lost_its_tag(
    db, monkeypatch, capsys
):
    _sync(monkeypatch, [ALBUM, SINGLE, SHORT], solo_nuevos=True)

    assert _video_ids(db) == {ALBUM["video_id"]}
    assert "Sencillos, Shorts y videos líricos omitidos: 2" in capsys.readouterr().out


@pytest.mark.parametrize(
    "description",
    [
        'Banda Uno - “Un Disco”\n\nTracklist:\n0:00 Primer Tema',
        "🇧🇷 Banda Uno - Un Disco (2022) • [Death Metal]\nfrom the vaults, remastered in 2024",
        'Banda Uno - “Un Disco”',
        "",
        None,
    ],
    ids=[
        "quoted-first-line-only",
        "from-second-line-only",
        "one-line",
        "empty",
        "none",
    ],
)
def test_an_album_matching_only_part_of_the_single_format_stays(db, monkeypatch, description):
    album = {**ALBUM, "description": description}
    _add(db, {**album, "description": description or ""})

    _sync(monkeypatch, [album], solo_nuevos=True)

    assert _video_ids(db) == {ALBUM["video_id"]}


def test_a_sync_removes_singles_and_shorts_already_in_the_db_with_their_tracks(
    db, monkeypatch, capsys
):
    album = _add(db, ALBUM, tracks=2)
    _add(db, SINGLE, tracks=1, similar_bands=1)
    _add(db, SHORT, tracks=1)

    # Incremental, and 2 of 3 albums: neither stops it, unlike the orphan cleanup.
    _sync(monkeypatch, [ALBUM, SINGLE, SHORT], solo_nuevos=True)

    assert _video_ids(db) == {ALBUM["video_id"]}
    assert _album_ids_with(db, Track) == {album}
    assert _album_ids_with(db, SimilarBand) == set()
    assert "Sencillos, Shorts y videos líricos sacados de la DB: 2" in capsys.readouterr().out


def test_a_full_sync_still_removes_an_album_no_longer_on_the_channel_with_its_tracks(db, monkeypatch):
    album = _add(db, ALBUM, tracks=2, similar_bands=1)
    _add(db, {**ALBUM, "video_id": "removed0001"}, tracks=2, similar_bands=1)

    _sync(monkeypatch, [ALBUM], solo_nuevos=False, cleanup_threshold=1.0)

    assert _video_ids(db) == {ALBUM["video_id"]}
    assert _album_ids_with(db, Track) == {album}
    assert _album_ids_with(db, SimilarBand) == {album}


def test_a_sync_leaves_lyric_videos_out_and_removes_one_already_in_the_db(db, monkeypatch, capsys):
    album = _add(db, ALBUM, tracks=2)
    _add(db, LYRIC_VIDEO, similar_bands=1)
    new_lyric_video = {**LYRIC_VIDEO, "video_id": "lyric000002"}

    _sync(monkeypatch, [ALBUM, LYRIC_VIDEO, new_lyric_video], solo_nuevos=True)

    assert _video_ids(db) == {ALBUM["video_id"]}
    assert _album_ids_with(db, Track) == {album}
    assert _album_ids_with(db, SimilarBand) == set()
    out = capsys.readouterr().out
    assert "Sencillos, Shorts y videos líricos omitidos: 2" in out
    assert "Sencillos, Shorts y videos líricos sacados de la DB: 1" in out


def test_an_album_named_lyric_video_stays(db, monkeypatch):
    album = {**ALBUM, "title": "🇧🇷 Banda Cinco - Lyric Video (2019) • [Death Metal] ⟨FULL ALBUM⟩"}

    _sync(monkeypatch, [album], solo_nuevos=True)

    assert _video_ids(db) == {ALBUM["video_id"]}
