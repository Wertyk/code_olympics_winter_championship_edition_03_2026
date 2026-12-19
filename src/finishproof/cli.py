"""Command line arguments, use case wiring and exit codes."""

from __future__ import annotations

import argparse
import errno
import os
import sys
from collections.abc import Sequence
from contextlib import suppress
from typing import NoReturn, TextIO

from finishproof import __version__
from finishproof.adapters import json_report, text_report
from finishproof.adapters.certificate_json import read_verification_inputs, write_certificate
from finishproof.adapters.input_error import ErrorCode, InputError, escaped
from finishproof.adapters.race_json import read_race
from finishproof.adapters.strict_json import STANDARD_INPUT
from finishproof.application.assumption import Assumption
from finishproof.application.audit import InternalError, audit
from finishproof.application.threshold import threshold
from finishproof.application.verify import verify
from finishproof.domain.model import LARGEST_K, UnknownSyncError, Verdict
from finishproof.domain.threshold import ThresholdResult

HELP = """Usage: finishproof COMMAND RACE [options]

Do the clock readings prove who finished first?

  audit       Show the verdict and the measurements that explain it.
  verify      Check whether a certificate proves its verdict for a race.
  threshold   Find how closely two clocks must agree to prove a winner.

RACE is a JSON file. Use - to read from standard input.
Add --json to print the answer as JSON.
Use finishproof COMMAND --help for details and examples.
Use finishproof --version to show the version.

Examples
  finishproof audit examples/photo_finish.json
  finishproof threshold examples/photo_finish.json --sync s1"""

_COMMON = """  --json         Print the answer as JSON.
  --help         Show this help.

Use - for one input file to read it from standard input."""

_ASSUME = f"""  --assume ID=K  Assume the clocks in sync ID agree within K milliseconds.
                 K must be a whole number from 0 to {LARGEST_K}."""

COMMAND_HELP = {
    "audit": f"""Usage: finishproof audit RACE [--assume ID=K] [--proof FILE] [--json]

Find out who could have won the race. See a proof, two possible finishes,
or the measurements that conflict.

  --proof FILE   Save the certificate to FILE, replacing it if it exists.
{_ASSUME}
{_COMMON}

Examples
  finishproof audit examples/photo_finish.json
  finishproof audit examples/photo_finish.json --assume s1=2 --proof proof.json""",
    "verify": f"""Usage: finishproof verify RACE CERTIFICATE [--assume ID=K] [--json]

Check the CERTIFICATE file against the measurements in the RACE file.
Use the same assumption you used to create the certificate.

{_ASSUME}
{_COMMON}

Examples (first save a certificate, then check it)
  finishproof audit examples/calibrated.json --proof proof.json
  finishproof verify examples/calibrated.json proof.json

  finishproof audit examples/photo_finish.json --assume s1=2 --proof proof.json
  finishproof verify examples/photo_finish.json proof.json --assume s1=2""",
    "threshold": f"""Usage: finishproof threshold RACE --sync ID [--json]

How far apart can the two clocks be and still prove a winner?

  --sync ID      Choose a sync from the RACE file. Try limits in milliseconds
                 in place of its original range.
{_COMMON}

Examples
  finishproof threshold examples/photo_finish.json --sync s1
  finishproof threshold examples/calibrated.json --sync s1 --json""",
}


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # Limit the argument itself without cutting off the name of a missing option.
        explanation, separator, argument = message.partition(": ")
        raise UsageError(escaped(explanation) + separator + escaped(argument))


def _assumption(value: str) -> Assumption:
    sync, _, digits = value.partition("=")
    if not sync or not digits.isascii() or not digits.isdecimal():
        raise UsageError(f"--assume expects ID=K with K from 0 to {LARGEST_K}")
    digits = digits.lstrip("0") or "0"
    if len(digits) > len(str(LARGEST_K)) or int(digits) > LARGEST_K:
        raise UsageError(f"--assume requires K from 0 to {LARGEST_K}")
    return Assumption(sync, int(digits))


def _arguments(argv: Sequence[str]) -> argparse.Namespace:
    command = argv[0]
    if command not in COMMAND_HELP:
        raise UsageError(f"unknown command {escaped(command)}. Use audit, verify or threshold. See --help.")
    parser = _Parser(prog=f"finishproof {command}", add_help=False, allow_abbrev=False)
    parser.add_argument("race")
    parser.add_argument("--json", action="store_true")
    if command == "threshold":
        parser.add_argument("--sync", required=True, action="append")
    else:
        parser.add_argument("--assume", action="append", type=_assumption)
    if command == "audit":
        parser.add_argument("--proof", action="append")
    elif command == "verify":
        parser.add_argument("certificate")
    args = parser.parse_args(argv[1:])
    args.command = command
    for option in ("assume", "sync", "proof"):
        values = getattr(args, option, None)
        if values:
            if len(values) > 1:
                raise UsageError(f"--{option} may appear only once")
            setattr(args, option, values[0])
    if command == "audit" and args.proof == STANDARD_INPUT:
        raise UsageError("--proof cannot write to standard input. Give an output file")
    if command == "verify" and args.race == args.certificate == STANDARD_INPUT:
        raise UsageError("standard input can supply only one file")
    return args


def _answer(args: argparse.Namespace) -> tuple[str, int]:
    if args.command == "verify":
        race, certificate = read_verification_inputs(args.race, args.certificate)
        checked = verify(race, certificate, args.assume)
        text = json_report.verify(checked) if args.json else text_report.verify(checked)
        return text, 0 if checked.verified else 4

    race = read_race(args.race)
    if args.command == "threshold":
        limit = threshold(race, args.sync)
        text = json_report.threshold(limit) if args.json else text_report.threshold(limit)
        return text, 3 if limit.result is ThresholdResult.INCONSISTENT else 0

    result = audit(race, args.assume)
    text = json_report.audit(result) if args.json else text_report.audit(result, race)
    if args.proof is not None:
        write_certificate(args.proof, args.race, result.certificate)
    return text, 3 if result.verdict is Verdict.INCONSISTENT else 0


def _command(arguments: list[str]) -> tuple[str, int]:
    if arguments == ["--help"]:
        return HELP, 0
    if arguments[0] in COMMAND_HELP and arguments[1:] == ["--help"]:
        return COMMAND_HELP[arguments[0]], 0
    if arguments == ["--version"]:
        return f"finishproof {__version__}", 0
    args = _arguments(arguments)
    try:
        return _answer(args)
    except UnknownSyncError as error:
        option = "--sync" if args.command == "threshold" else "--assume"
        raise InputError(ErrorCode.REFERENCE, option, str(error)) from None


def _write(stream: TextIO | None, text: str) -> bool:
    """Only a reader going away makes an incomplete write acceptable."""
    if stream is None:
        return False
    line = text + "\n"
    try:
        # A redirected stream may have a non-ASCII console encoding.
        if hasattr(stream, "buffer"):
            written = stream.buffer.write(line.encode("ascii"))
        else:
            written = stream.write(line)
        stream.flush()
        return written == len(line)
    except (OSError, ValueError) as error:
        # A second failed flush at interpreter shutdown would override the command's exit code.
        if stream is sys.__stdout__ or stream is sys.__stderr__:
            with suppress(OSError, ValueError), open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), stream.fileno())
        return _reader_went_away(error)


def _reader_went_away(error: Exception) -> bool:
    if isinstance(error, BrokenPipeError):
        return True
    # Windows reports a pipe that lost its reader as an invalid argument.
    return sys.platform == "win32" and isinstance(error, OSError) and error.errno == errno.EINVAL


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        if not arguments:
            _write(sys.stderr, HELP)
            return 2
        text, code = _command(arguments)
        if not _write(sys.stdout, text):
            raise InputError(ErrorCode.IO, "standard output", "cannot be written")
        return code
    except UsageError as error:
        _write(sys.stderr, f"finishproof: {error}")
        return 2
    except InputError as error:
        _write(sys.stderr, str(error))
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        detail = error.explanation if isinstance(error, InternalError) else type(error).__name__
        if not detail.isascii() or not detail.isprintable():
            detail = ascii(detail)[1:-1]
        _write(sys.stderr, f"finishproof: internal error: {detail}")
        return 1
