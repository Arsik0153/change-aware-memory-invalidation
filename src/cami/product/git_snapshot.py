"""Read product inputs from Git objects, independently of dirty checkout files."""

from collections.abc import Iterable
from pathlib import Path

from cami.errors import InputError
from cami.models import safe_path
from cami.product.inputs import code_input, configuration_inputs, excluded, within
from cami.repository import MAX_FILE_BYTES, Blob, Snapshot, git, resolve

# git() captures stdout in memory. Bound both payload and framing overhead.
_BATCH_BYTES = 2 * MAX_FILE_BYTES
_BATCH_OBJECTS = 2048
_Entry = tuple[str, str, str, int]  # mode, kind, object ID, size


def _limitation(mode: str, kind: str, size: int) -> str | None:
    return ("submodule_unsupported" if kind == "commit" else
            "symlink_unsupported" if mode == "120000" else
            "file_too_large" if size > MAX_FILE_BYTES else None)


def _non_lfs_content(raw: bytes) -> bytes | None:
    return None if raw.startswith(b"version https://git-lfs.github.com/spec/v1") else raw


def _read_batch(root: Path, sizes: dict[str, int]) -> dict[str, bytes | None]:
    request = ("\n".join(sizes) + "\n").encode()
    data = git(root, "cat-file", "--batch", input_bytes=request)
    contents: dict[str, bytes | None] = {}
    offset = 0
    for blob_id, size in sizes.items():
        # Match the entire header against ls-tree, then consume exactly size bytes.
        header = f"{blob_id} blob {size}\n".encode()
        start = offset + len(header)
        end = start + size
        if not data.startswith(header, offset) or data[end:end + 1] != b"\n":
            if data.startswith(f"{blob_id} missing\n".encode(), offset):
                raise InputError(f"Git blob unavailable offline: {blob_id}")
            raise InputError(f"Invalid Git cat-file response for {blob_id}")
        contents[blob_id] = _non_lfs_content(data[start:end])
        offset = end + 1
    if offset != len(data):
        raise InputError("Unexpected trailing data from Git cat-file")
    return contents


def _read_sources(root: Path, entries: Iterable[_Entry]) -> dict[str, bytes | None]:
    contents: dict[str, bytes | None] = {}
    batch: dict[str, int] = {}
    total = 0
    for mode, kind, blob_id, size in entries:
        if _limitation(mode, kind, size) is not None or blob_id in batch or blob_id in contents:
            continue
        if len(batch) >= _BATCH_OBJECTS or total + size > _BATCH_BYTES:
            contents.update(_read_batch(root, batch))
            batch.clear()
            total = 0
        batch[blob_id] = size
        total += size
    if batch:
        contents.update(_read_batch(root, batch))
    return contents


def read_product_snapshot(root: Path, revision: str,
                          source_roots: tuple[str, ...] | None) -> Snapshot:
    oid = resolve(root, revision)
    roots = source_roots or (".",)
    available: dict[str, _Entry] = {}
    for entry in git(root, "ls-tree", "-rzl", "--full-tree", oid).split(b"\0"):
        if not entry:
            continue
        info, raw_path = entry.split(b"\t", 1)
        try:
            path = safe_path(raw_path.decode("utf-8"))
        except (ValueError, UnicodeError) as error:
            raise InputError("Git contains an unsupported path") from error
        mode, kind, blob_id, size = info.decode().split()
        available[path] = (mode, kind, blob_id, int(size) if size != "-" else 0)
    sources = sorted(path for path, (mode, kind, _, _) in available.items()
                     if not excluded(path) and (code_input(path, roots)
                     or ((kind == "commit" or (mode == "120000" and not path.endswith(".json")))
                         and any(within(path, root) or within(root, path) for root in roots))))
    contents = _read_sources(root, (available[path] for path in sources))
    blobs: dict[str, Blob] = {}

    def read(path: str) -> bytes | None:
        mode, kind, blob_id, size = available[path]
        limitation = _limitation(mode, kind, size)
        content = None
        if limitation is None:
            # Only configuration_inputs requests additional objects, as it follows extends.
            if blob_id not in contents:
                contents[blob_id] = _non_lfs_content(git(root, "cat-file", "blob", blob_id))
            content = contents[blob_id]
            if content is None:
                limitation = "lfs_unsupported"
        blobs[path] = Blob(path, blob_id, mode, content, limitation)
        return content

    for path in sources:
        read(path)
    configuration_inputs(sources, available.__contains__, read)
    return Snapshot("symbol-search", oid, tuple(blobs[path] for path in sorted(blobs)))
