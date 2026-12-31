"""Replay inventory must preserve exact inputs while bounding file reads."""

import hashlib
import io
from pathlib import Path

import pytest

from integrations.opencode import task_replay as replay

CHUNK = replay._HASH_CHUNK_SIZE


def test_inventory_matches_whole_file_hashes_and_modes(tmp_path):
    expected = {}
    for size in (0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 3 * CHUNK + 17):
        path = tmp_path / str(size)
        data = (bytes(range(251)) * (size // 251 + 1))[:size]
        path.write_bytes(data)
        mode = 0o755 if size % 2 else 0o640
        path.chmod(mode)
        expected[path.name] = {"sha256": hashlib.sha256(data).hexdigest(), "mode": mode}
    assert replay.inventory(tmp_path) == expected


def test_bounded_reads_handle_short_chunks(tmp_path, monkeypatch):
    data = bytes(range(251)) * 2048
    (tmp_path / "input").write_bytes(data)

    class ShortReader(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= CHUNK
            return super().read(size)

        def readinto(self, buffer):
            assert 0 < len(buffer) <= CHUNK
            return super().readinto(memoryview(buffer)[:4093])

    stream = ShortReader(data)
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: stream)
    assert replay.inventory(tmp_path)["input"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert stream.closed


@pytest.mark.parametrize("size", [0, 7, CHUNK, 2 * CHUNK + 3])
def test_growth_stops_after_one_extra_byte(tmp_path, monkeypatch, size):
    (tmp_path / "input").write_bytes(b"x" * size)

    class GrowingReader(io.BytesIO):
        def read(self, count=-1):
            assert 0 < count <= size + 1 - self.tell()
            return super().read(count)

        def readinto(self, buffer):
            assert 0 < len(buffer) <= size + 1 - self.tell()
            return super().readinto(buffer)

    stream = GrowingReader(b"x" * (size + CHUNK))
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: stream)
    with pytest.raises(ValueError, match="^workspace changed during capture$"):
        replay.inventory(tmp_path)
    assert stream.closed


@pytest.mark.parametrize("size", [7, CHUNK, 2 * CHUNK + 3])
def test_truncation_during_capture(tmp_path, monkeypatch, size):
    (tmp_path / "input").write_bytes(b"x" * size)
    stream = io.BytesIO(b"x" * (size - 1))
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: stream)
    with pytest.raises(ValueError, match="^workspace changed during capture$"):
        replay.inventory(tmp_path)


@pytest.mark.parametrize("bound", ["MAX_BYTES", "MAX_FILES"])
def test_replay_bound_checked_before_open(tmp_path, monkeypatch, bound):
    (tmp_path / "input").write_bytes(b"x")
    monkeypatch.setattr(replay, bound, 0)
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: pytest.fail("opened input"))
    with pytest.raises(ValueError, match="^workspace exceeds replay bound$"):
        replay.inventory(tmp_path)
