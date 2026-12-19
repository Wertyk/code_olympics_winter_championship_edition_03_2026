"""Command line arguments, use case wiring and exit codes."""

from __future__ import annotations

import argparse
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
from finishproof.application.audit import audit
from finishproof.application.threshold import threshold
from finishproof.application.verify import verify
from finishproof.domain.model import LARGEST_K, UnknownSyncError, Verdict
from finishproof.domain.threshold import ThresholdResult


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
    if not argv or argv[0] not in ("audit", "verify", "threshold"):
        raise UsageError("expected audit, verify, threshold or --version")
    command = argv[0]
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
        raise UsageError("--proof requires an output file. '-' is for input only")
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


def _write(stream: TextIO | None, text: str) -> None:
    if stream is None:
        return
    try:
        # A redirected stream may have a non-ASCII console encoding.
        if hasattr(stream, "buffer"):
            stream.buffer.write((text + "\n").encode("ascii"))
        else:
            stream.write(text + "\n")
        stream.flush()
    except (OSError, ValueError):
        # Python flushes again on shutdown. Do not retry a broken pipe then.
        with suppress(OSError, ValueError), open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), stream.fileno())


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        if arguments == ["--version"]:
            _write(sys.stdout, f"finishproof {__version__}")
            return 0
        args = _arguments(arguments)
        try:
            text, code = _answer(args)
        except UnknownSyncError as error:
            option = "--sync" if args.command == "threshold" else "--assume"
            raise InputError(ErrorCode.REFERENCE, option, str(error)) from None
        _write(sys.stdout, text)
        return code
    except UsageError as error:
        _write(sys.stderr, f"finishproof: {error}")
        return 2
    except InputError as error:
        _write(sys.stderr, str(error))
        return 2
    except KeyboardInterrupt:
        return 130
    except Exception:
        _write(sys.stderr, "finishproof: internal error")
        return 1
