"""Bound Docker lifecycle. Only immutable IDs with our fresh label may be stopped."""

import os
import re
import threading
import time

from integrity import require

LABEL = "cami.behavior.v5"


def succeeded(result):
    return (
        type(result.get("returncode")) is int
        and result["returncode"] == 0
        and result.get("timed_out", False) is False
    )


class Resources:
    def __init__(self, directory, command, save):
        self.directory, self.command, self.save = directory, command, save
        self.halted = threading.Event()
        self.lock = threading.RLock()
        self.owned = {}
        self.events = []
        self.binding = {}

    def check(self):
        if os.path.lexists(self.directory / "STOPPED.json"):
            self.halted.set()
        require(not self.halted.is_set(), "execution stopped")

    def stop(self, reason, **details):
        self.halted.set()
        record = dict(reason=reason, **details)
        self.events.append(record)
        try:
            self.save(self.directory / "STOPPED.json", record)
        except Exception as error:
            self.events.append({"stop_write_error": type(error).__name__})

    def query(self, *args):
        result = self.command(["docker", *args], timeout=10)
        require(succeeded(result), "Docker status unavailable")
        return result["stdout"].strip()

    def locate(self, name):
        item = self.owned[name]
        kind = item["kind"]
        # A failed inspect is never absence. A successful full ID/name listing
        # also detects a renamed known ID or a foreign replacement at our name.
        options = ["--all"] if kind == "container" else []
        field = "Names" if kind == "container" else "Name"
        rows = self.query(kind, "ls", *options, "--no-trunc", "--format", "{{.ID}} {{." + field + "}}")
        matches = []
        for line in rows.splitlines():
            identifier, actual = line.split()
            if actual == name or identifier == item.get("id"):
                require(re.fullmatch("[0-9a-f]{64}", identifier), "invalid Docker ID")
                require(actual == name and identifier == item.get("id", identifier), "resource identity changed")
                matches.append(identifier)
        if not matches:
            return None
        (identifier,) = matches
        selector = ".Config.Labels" if kind == "container" else ".Labels"
        value = self.query(kind, "inspect", "--format", "{{index " + selector + ' "' + LABEL + '"}}', identifier)
        require(value == item["nonce"], "foreign resource")
        item["id"] = identifier
        return identifier

    def remove(self, name, *, kill=False, automatic=False):
        with self.lock:
            item = self.owned[name]
            kind = item["kind"]
            event = {"name": name, "kind": kind, "kill": kill, "automatic": automatic}
            self.events.append(event)
            try:
                identifier = self.locate(name)
                if automatic and identifier:
                    # --rm can finish just after the CLI exits.
                    time.sleep(0.2)
                    identifier = self.locate(name)
                if identifier:
                    op = ["kill"] if kill else (["rm", "--force"] if kind == "container" else ["network", "rm"])
                    result = event["removal"] = self.command(["docker", *op, identifier], timeout=15)
                else:
                    result = {"returncode": 0, "wall_seconds": 0, "absent": True}
                event["absent"] = self.locate(name) is None if identifier else True
                if not kill:
                    require(
                        event["absent"] and succeeded(result) and not (automatic and identifier),
                        "resource removal failed or unexpected",
                    )
                return result
            except Exception as exc:
                event["error"] = type(exc).__name__
                self.stop("cleanup or ownership unverified", name=name)
                return {"returncode": 1, "wall_seconds": 0, "error": event["error"]}

    def interrupt(self):
        # Repeat while a CLI may still be creating a container. Do not lose
        # pending names on a negative observation or assume a kill removed it.
        with self.lock:
            for name, item in self.owned.items():
                if item["kind"] == "container" and not item.get("finished"):
                    self.remove(name, kill=True)

    def cleanup(self):
        for name in reversed(self.owned):
            self.remove(name)
        self.save(self.directory / "cleanup.json", {"resources": self.owned, "events": self.events})
        self.check()

    def create(self, argv, name, role, **kwargs):
        self.check()
        kind = "network" if role == "network" else "container"
        nonce = os.urandom(16).hex()
        index = 3 if kind == "network" else 2
        argv[index:index] = ["--label", LABEL + "=" + nonce]
        with self.lock:
            require(name not in self.owned, "resource name reused")
            item = self.owned[name] = dict(kind=kind, role=role, nonce=nonce)
        self.check()
        result = None
        try:
            result = self.command(argv, **kwargs)
            if role == "grader":
                if result["returncode"] not in (0, 1) or result.get("timed_out"):
                    self.stop(
                        "grader process failed",
                        name=name,
                        returncode=result["returncode"],
                        timed_out=result.get("timed_out", False),
                    )
            else:
                require(succeeded(result), "creation failed")
                with self.lock:
                    identifier = self.locate(name)
                    require(identifier and identifier == result["stdout"].strip(), "creation ID mismatch")
                    if kind == "container":
                        image = self.query("container", "inspect", "--format", "{{.Image}}", identifier)
                        item["image"] = image
                        require(image == argv[argv.index("--entrypoint") + 2], "wrong running image")
        except BaseException:
            self.stop("resource creation or grader process failed", name=name)
            raise
        finally:
            # run.execute always removes the worker in its finally block,
            # including failed starts. Its successful rm gates state scrubbing.
            if role == "grader" or (role != "worker" and self.halted.is_set()):
                automatic = role == "grader" and result is not None and not result.get("timed_out")
                self.remove(name, automatic=automatic)
                item["finished"] = True
        # Forward even a timed-out process so real_cases can persist the raw receipt.
        if role != "grader":
            self.check()
        return result

    def network(self, *args):
        self.check()
        argv = ["docker", *map(str, args)]
        if argv[1:3] == ["network", "create"]:
            result = self.create(argv, argv[-1], "network")
        elif argv[1] == "run":
            result = self.create(argv, argv[argv.index("--name") + 1], "proxy")
        else:
            require(
                argv[1:3] == ["network", "connect"] and all(n in self.owned for n in argv[-2:]),
                "unexpected network operation",
            )
            result = self.command(argv)
            require(succeeded(result), "network connect failed")
        self.check()
        return result["stdout"].strip()

    def call(self, argv, **kwargs):
        argv = list(map(str, argv))
        if argv[:3] == ["docker", "rm", "--force"]:
            name = argv[-1]
            if name not in self.owned:
                self.stop("worker never registered")
                return {"returncode": 1, "wall_seconds": 0}
            item = self.owned[name]
            require(item["role"] == "worker", "unexpected removal")
            result = self.remove(name)
            item["finished"] = True
            if result.get("absent"):
                self.stop("worker vanished before removal")
                result["returncode"] = 1
            return result
        self.check()
        if argv[:2] != ["docker", "run"]:
            result = self.command(argv, **kwargs)
            if argv[:2] == ["docker", "exec"] and not succeeded(result):
                self.stop(
                    "worker process failed",
                    returncode=result.get("returncode"),
                    timed_out=result.get("timed_out", False),
                )
            return result
        require(
            "--pull=never" in argv and argv[argv.index("--entrypoint") + 2] == self.binding["image"],
            "unexpected runtime image",
        )
        if "cami.rust.dev.owned=true" not in argv:
            require(
                "--network=none" in argv and "/grader/grade.py" in argv and "--rm" in argv, "unexpected container"
            )
            name = "cami-v5-grade-" + os.urandom(16).hex()
            argv[2:2] = ["--name", name]
            return self.create(argv, name, "grader", **kwargs)
        runtime = self.directory.parent / "freeze/runtime"
        for old, new, guest in [
            ("worker.py", "worker/worker.py", "worker.py"),
            ("task_env_plugin", "task-env-plugin", "task-env-plugin"),
        ]:
            mount = f"type=bind,src={self.binding['source'] / old},dst=/opt/{guest},readonly"
            argv[argv.index(mount)] = f"type=bind,src={runtime / new},dst=/opt/{guest},readonly"
        i = argv.index("--entrypoint")
        argv[i:i] = [
            "--mount",
            f"type=bind,src={runtime / 'worker'},dst=/opt/dec12-worker,readonly",
            "--env",
            "CAMI_WIRE_EXPECTED_TOOL_SCHEMA_SHA256=" + self.binding["digest"],
        ]
        return self.create(argv, argv[argv.index("--name") + 1], "worker", **kwargs)
