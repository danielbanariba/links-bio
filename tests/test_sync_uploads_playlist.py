"""run_sync when YouTube returns no channel for the uploads playlist.

From 2026-11-16 to 2026-12-26 every sync asked YouTube for a channel that had
been terminated, printed "ERROR: No se encontro la playlist de uploads." and
returned normally: links-bio-sync.service ended successfully, its OnFailure
alert never fired, and the site was rebuilt with the same data twice a day.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import sync_youtube_to_db


class _Request:
    def __init__(self, response):
        self.response = response

    def execute(self):
        return self.response


class _Channels:
    """channels().list() answering "no such channel", as YouTube does for a terminated one."""

    def __init__(self):
        self.calls = []

    def list(self, **kwargs):
        self.calls.append(kwargs)
        return _Request({"items": []})


class _Client:
    def __init__(self):
        self.channels_api = _Channels()

    def channels(self):
        return self.channels_api


@pytest.mark.parametrize(
    ("api_key", "asked", "named"),
    [
        ("fake-key", {"id": "UCterminated"}, "UCterminated"),
        (None, {"mine": True}, "OAuth"),
    ],
    ids=["api-key-with-channel-id", "oauth-mine"],
)
def test_without_a_channel_the_sync_fails_and_names_the_channel_it_asked_for(
    monkeypatch, capsys, api_key, asked, named
):
    if api_key:
        monkeypatch.setenv("YOUTUBE_API_KEY", api_key)
    else:
        monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.setenv("YOUTUBE_CHANNEL_ID", "UCterminated")
    monkeypatch.setitem(sync_youtube_to_db._yt, "client", None)
    client = _Client()

    with pytest.raises(RuntimeError, match="playlist de uploads"):
        sync_youtube_to_db.run_sync(youtube_client=client)

    call = client.channels_api.calls[0]
    assert {key: call[key] for key in asked} == asked
    assert named in capsys.readouterr().out
