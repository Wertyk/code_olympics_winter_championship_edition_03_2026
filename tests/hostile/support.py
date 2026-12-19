"""Run the public commands, using a fresh process for wall-clock deadlines."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns
from typing import Any
from unittest.mock import patch

from finishproof.cli import main

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"
PHOTO = EXAMPLES / "photo_finish.json"
CALIBRATED = EXAMPLES / "calibrated.json"
PROOF = ROOT / "tests" / "adapters" / "photo_finish_k2.certificate.json"
CONFLICT = PROOF.with_name("contradiction.certificate.json")
Document = dict[str, Any]


def encoded(document: Document) -> bytes:
    return json.dumps(document, separators=(",", ":")).encode("ascii")


def changed(source: Path, value: object, *path: str | int) -> bytes:
    document = json.loads(source.read_bytes())
    parent = document
    for part in path[:-1]:
        parent = parent[part]
    parent[path[-1]] = value
    return encoded(document)


@dataclass(frozen=True)
class Reply:
    code: int
    out: str
    err: str

    def error(self, expected: str | None = None) -> None:
        assert self.code == 2, self
        match = re.fullmatch(r"error\[(E_[A-Z_]+)\] .+: .+", self.err.rstrip())
        assert match, self.err
        if expected is not None:
            assert match[1] == expected, self.err

    def answer(self, code: int = 0) -> Document:
        assert self.code == code, self
        return json.loads(self.out)


def command(*args: str | Path, data: bytes = b"", timed: bool = False) -> Reply:
    argv = [str(arg) for arg in args]
    if argv:
        argv.append("--json")
    reply = timed_command(argv, data) if timed else captured_command(argv, data)
    assert reply.code in (0, 2, 3, 4), reply
    assert "Traceback" not in reply.out + reply.err
    assert reply.out.isascii() and reply.err.isascii()
    if reply.code == 2:
        assert reply.out == "" and reply.err.strip(), reply
    else:
        assert reply.err == "" and reply.out.strip(), reply
    return reply


def captured_command(argv: list[str], data: bytes) -> Reply:
    out, err = io.StringIO(), io.StringIO()
    with io.TextIOWrapper(io.BytesIO(data)) as source, patch.object(sys, "stdin", source):
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        if "-" in argv:
            limit = 262_144 if argv[0] == "verify" and argv[2] == "-" else 65_536
            assert source.buffer.tell() <= limit + 1
    return Reply(code, out.getvalue(), err.getvalue())


def timed_command(argv: list[str], data: bytes) -> Reply:
    seconds = {"audit": 2, "verify": 2, "threshold": 10}[argv[0]]
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    start = perf_counter_ns()
    run = subprocess.run(
        [sys.executable, "-m", "finishproof", *argv], env=env, input=data, capture_output=True,
        timeout=seconds,
    )
    elapsed = perf_counter_ns() - start
    assert elapsed <= seconds * 1_000_000_000, (argv, elapsed)
    return Reply(run.returncode, run.stdout.decode("ascii"), run.stderr.decode("ascii"))
