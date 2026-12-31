import hashlib
import io
from pathlib import Path

import pytest

from cami.artifacts import file_hash


# 124 KiB ends exactly after the first 64 KiB read.
@pytest.mark.parametrize("size", [0, 1, 4095, 4096, 4097, 124 * 1024, 1024 * 1024 + 1])
def test_file_hash_matches_binary_sha256(tmp_path: Path, size: int) -> None:
    path = tmp_path / "evidence.bin"
    data = (bytes(range(251)) * (size // 251 + 1))[:size]
    path.write_bytes(data)
    assert file_hash(path) == hashlib.sha256(data).hexdigest()


def test_file_hash_reads_bounded_chunks_until_eof(monkeypatch: pytest.MonkeyPatch) -> None:
    class ShortReads(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None and 0 < size <= 64 * 1024
            if not self.tell():
                assert size <= 8192
                return super().read(min(size, 37))
            return super().read(size)

    data = bytes(range(251)) * 2048
    stream = ShortReads(data)
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: stream)
    assert file_hash(Path("evidence.bin")) == hashlib.sha256(data).hexdigest()
    assert stream.closed


def test_file_hash_propagates_read_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class BrokenStream(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell():
                raise OSError("read failed")
            return super().read(size)

    stream = BrokenStream(b"partial evidence")
    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: stream)
    with pytest.raises(OSError, match="read failed"):
        file_hash(Path("evidence.bin"))
    assert stream.closed
