"""Bounded input and complete ASCII output, including pipes shared with other programs."""

from __future__ import annotations

import errno
import io
import os
import selectors
import sys
from typing import BinaryIO, TextIO

from finishproof.adapters.input_error import ErrorCode, InputError

STANDARD_INPUT = "-"
FileName = str | os.PathLike[str]


def _wait(stream: BinaryIO, event: int) -> None:
    # Changing the blocking flag would also affect other copies of the descriptor.
    with selectors.DefaultSelector() as selector:
        selector.register(stream, event)
        selector.select()


def read_source(
    name: FileName, limit: int, stdin: BinaryIO | None = None
) -> tuple[bytes, os.stat_result | None]:
    """Keep the identity of the open file. A path such as /dev/stdin can identify a different file."""
    name = os.fspath(name)
    try:
        if name == STANDARD_INPUT:
            stream = stdin if stdin is not None else getattr(sys.stdin, "buffer", None)
            if stream is None:
                raise OSError("standard input is not available")
            return _read_stream(stream, limit)
        with open(name, "rb", buffering=0, opener=_open_nonblocking) as source:
            return _read_stream(source, limit)
    except (OSError, ValueError) as error:
        raise InputError(ErrorCode.IO, name, _why_not_opened(error)) from None


def _open_nonblocking(name: str, flags: int) -> int:
    # Opening a named pipe must not hang when no writer has connected.
    return os.open(name, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0))


def _read_stream(stream: BinaryIO, limit: int) -> tuple[bytes, os.stat_result | None]:
    try:
        descriptor = stream.fileno()
    except io.UnsupportedOperation:
        descriptor = None  # In-memory input has no file to protect.
    identity = os.fstat(descriptor) if descriptor is not None else None
    nonblocking = descriptor is not None and os.name == "posix" and not os.get_blocking(descriptor)
    data = bytearray()
    while len(data) <= limit:
        chunk = _read_chunk(stream, limit + 1 - len(data), nonblocking)
        if chunk is None:
            _wait(stream, selectors.EVENT_READ)
        elif not chunk:
            break
        else:
            data.extend(chunk)
    return bytes(data), identity


def _read_chunk(stream: BinaryIO, size: int, nonblocking: bool) -> bytes | None:
    try:
        if not isinstance(stream, io.BufferedReader):
            return stream.read(size)
        # read1 preserves buffered bytes without reading ahead, but can return b"" on a pause.
        chunk = stream.read1(size)
        if not chunk and nonblocking:
            return stream.raw.read(size)
        return chunk
    except BlockingIOError:
        return None


def _why_not_opened(error: Exception) -> str:
    # Messages of the system may be translated and are not ASCII everywhere, so they are not passed on.
    if isinstance(error, FileNotFoundError):
        return "no such file"
    if isinstance(error, IsADirectoryError):
        return "is a directory"
    if isinstance(error, PermissionError):
        return "permission denied"
    return "cannot be read"


def _write_bytes(stream: BinaryIO, data: bytes) -> None:
    # Raw writes account for every byte here, with nothing left to flush at interpreter shutdown.
    if isinstance(stream, io.BufferedWriter):
        stream = stream.raw
    pending = memoryview(data)
    while pending:
        try:
            count = stream.write(pending)
        except BlockingIOError as error:
            pending = pending[getattr(error, "characters_written", 0):]
            count = None
        if count is None:
            if pending:
                _wait(stream, selectors.EVENT_WRITE)
        elif count <= 0:
            raise OSError("short write")
        else:
            pending = pending[count:]


def write_output(stream: TextIO | None, text: str) -> bool:
    """Only a reader going away makes an incomplete write acceptable."""
    if stream is None:
        return False
    line = text + "\n"
    try:
        if hasattr(stream, "buffer"):
            _write_bytes(stream.buffer, line.encode("ascii"))
        elif stream.write(line) != len(line):
            return False
        stream.flush()
        return True
    except BrokenPipeError:
        return True
    except (OSError, ValueError) as error:
        # Windows reports a pipe that lost its reader as an invalid argument.
        return sys.platform == "win32" and isinstance(error, OSError) and error.errno == errno.EINVAL
