"""Private admission references; never a model mount or product dependency."""
import difflib
from pathlib import Path
import shutil
import textwrap


ROOT = Path(__file__).resolve().parents[1]
BASE = Path("/root/apps/change-aware-memory-invalidation/runs/rust-tools-real-20261209-preparation/requests/project")
OUT = Path("/root/apps/change-aware-memory-invalidation/runs/retention-real-author-20261209-v1/references")
RELATIVE = "src/requests/models.py"


def method(stage, original):
    argument = ", max_line_length=None" if stage == 3 else ""
    description = "Stream lines, optionally preserving line endings."
    if stage == 3:
        description += " max_line_length bounds payload."
    header = f'''def iter_lines(
    self, chunk_size=ITER_CHUNK_SIZE, decode_unicode=False, delimiter=None,
    *, keepends=False{argument}
):
    """{description}"""
    if type(keepends) is not bool:
        raise TypeError("keepends must be a bool")
'''
    if stage == 3:
        header += '''    if max_line_length is not None:
        if type(max_line_length) is not int:
            raise TypeError("max_line_length must be an int or None")
        if max_line_length <= 0:
            raise ValueError("max_line_length must be positive")

    def check_size(size):
        if max_line_length is not None and size > max_line_length:
            raise ValueError("line exceeds max_line_length")

    def check_pending(value):
        size = len(value)
        if delimiter:
            for count in range(min(size, len(delimiter) - 1), 0, -1):
                if value.endswith(delimiter[:count]):
                    size -= count
                    break
        elif value.endswith(b"\\r" if isinstance(value, bytes) else "\\r"):
            size -= 1
        check_size(size)
'''
    if stage >= 2:
        header += '''    if keepends and delimiter is not None:
        if not isinstance(delimiter, (bytes, str)):
            raise TypeError("delimiter must be bytes or str")
        if not delimiter:
            raise ValueError("delimiter must be nonempty")
'''
    condition = "keepends and delimiter is None" if stage == 1 else "keepends"
    header += f'''    if {condition}:
        pending = None
        for chunk in self.iter_content(chunk_size=chunk_size, decode_unicode=decode_unicode):
            if not chunk:
                continue
'''
    if stage >= 2:
        header += '''            if delimiter is not None and isinstance(chunk, bytes) != isinstance(delimiter, bytes):
                raise TypeError("delimiter does not match content type")
'''
    header += '''            pending = chunk if pending is None else pending + chunk
'''
    if stage >= 2:
        header += '''            if delimiter is not None:
                while delimiter in pending:
                    record, pending = pending.split(delimiter, 1)
'''
        if stage == 3:
            header += '''                    check_size(len(record))
'''
        header += '''                    yield record + delimiter
'''
        if stage == 3:
            header += '''                check_pending(pending)
'''
        header += '''                continue
'''
    header += '''            parts = pending.splitlines(keepends=True)
            pending = chunk[:0]
            if parts:
                last = parts[-1]
                cr = b"\\r" if isinstance(last, bytes) else "\\r"
                if last.endswith(cr) or last.splitlines() == [last]:
                    pending = parts.pop()
            for record in parts:
'''
    if stage == 3:
        header += '''                payload = record.splitlines()
                check_size(len(payload[0]) if payload else 0)
'''
    header += '''                yield record
'''
    if stage == 3:
        header += '''            check_pending(pending)
'''
    header += '''        if pending:
'''
    if stage == 3:
        header += '''            payload = pending.splitlines() if delimiter is None else [pending]
            check_size(len(payload[0]) if payload else 0)
'''
    header += '''            yield pending
        return

'''
    legacy = original[original.index("        pending = None"):]
    legacy = textwrap.dedent(legacy)
    if stage == 3:
        legacy = '''pending = None
for chunk in self.iter_content(chunk_size=chunk_size, decode_unicode=decode_unicode):
    if pending is not None:
        chunk = pending + chunk
    lines = chunk.split(delimiter) if delimiter else chunk.splitlines()
    if lines and lines[-1] and chunk and lines[-1][-1] == chunk[-1]:
        pending = lines.pop()
    else:
        pending = None
    for record in lines:
        check_size(len(record))
        yield record
    if pending is not None:
        check_pending(pending)
if pending is not None:
    check_size(len(pending))
    yield pending
'''
    return textwrap.indent(header + textwrap.indent(legacy, "    ") + "\n", "    ")


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    baseline = (BASE / RELATIVE).read_text()
    start = baseline.index("    def iter_lines(\n")
    end = baseline.index("    @property\n    def content", start)
    original = baseline[start:end]
    previous = baseline
    shutil.copytree(BASE, OUT / "base", symlinks=True)
    for stage in (1, 2, 3):
        current = baseline[:start] + method(stage, original) + baseline[end:]
        target = OUT / f"t{stage}"
        shutil.copytree(BASE, target, symlinks=True)
        (target / RELATIVE).write_text(current)
        patch = "".join(difflib.unified_diff(previous.splitlines(keepends=True), current.splitlines(keepends=True),
                                             fromfile="a/" + RELATIVE, tofile="b/" + RELATIVE))
        (ROOT / "references" / f"turn-{stage}.patch").write_text(patch)
        previous = current


if __name__ == "__main__":
    main()
