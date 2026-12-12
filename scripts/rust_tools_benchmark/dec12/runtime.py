"""Freeze an identical task environment + aggregate-only wire counter for both arms."""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

HERE = Path(__file__).resolve().parent


def prepare(out, source):
    import tiktoken
    import tiktoken_ext
    import tiktoken_ext.openai_public
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source / "index.js", out / "task-env-base.js")
    for name in ("wire_capture.js", "wire_counter.py"):
        shutil.copyfile(HERE / name, out / name)
    (out / "package.json").write_text('{"type":"module","exports":"./index.js"}\n')
    (out / "index.js").write_text("import base from './task-env-base.js';\nimport {setupCapture} from './wire_capture.js';\n"
        "export default {id:base.id,setup:async api=>{const stopBase=await base.setup(api);const stop=await setupCapture(api);"
        "return()=>{stop();stopBase?.();};}};\n")
    tokenizer = out / "tokenizer"
    tokenizer.mkdir()
    for name, directory in (("tiktoken", Path(tiktoken.__file__).parent),
                            ("tiktoken_ext", Path(next(iter(tiktoken_ext.__path__))))):
        shutil.copytree(directory, tokenizer / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    definition = inspect.getsource(tiktoken_ext.openai_public.o200k_base)
    url = re.search(r'"(https://[^\"]+\.tiktoken)"', definition).group(1)
    key = hashlib.sha1(url.encode()).hexdigest()
    cache = Path(os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache"))))
    if not (cache / key).is_file():
        raise ValueError("Pinned tokenizer cache missing; runtime preparation never downloads dependencies")
    expected_hash = re.search(r'expected_hash="([a-f0-9]{64})"', definition).group(1)
    if hashlib.sha256((cache / key).read_bytes()).hexdigest() != expected_hash:
        raise ValueError("Tokenizer cache digest mismatch; refuse rather than download")
    target = out / "tokenizer-cache"
    target.mkdir()
    shutil.copyfile(cache / key, target / key)
    # Verify the expected published table digest through the installed constructor.
    original = os.environ.get("TIKTOKEN_CACHE_DIR")
    os.environ["TIKTOKEN_CACHE_DIR"] = str(target)
    try:
        tiktoken_ext.openai_public.o200k_base()
    finally:
        if original is None:
            os.environ.pop("TIKTOKEN_CACHE_DIR", None)
        else:
            os.environ["TIKTOKEN_CACHE_DIR"] = original
    files = {str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.rglob("*")) if p.is_file()}
    manifest = {"schema": "cami-dec12-wire-runtime/1", "files": files, "encoding": "o200k_base",
                "tiktoken_version": tiktoken.__version__, "request_body_storage": "memory/private stdin pipe only",
                "helper": "python -I -S, cwd=/, fixed frozen tokenizer path; no site/pth/cwd/PYTHONPATH imports",
                "counter_limit": "Counts http.request hook invocations, not independently attested real delivery/retries/billing"}
    (out / "runtime-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for p in out.rglob("*"):
        if p.is_file():
            p.chmod(0o444)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--task-env-source", type=Path, default=HERE.parent / "task_env_plugin")
    args = parser.parse_args()
    print(json.dumps({"out": str(args.out.resolve()), "files": len(prepare(args.out.resolve(), args.task_env_source)["files"]), "real_model_calls": 0}))
