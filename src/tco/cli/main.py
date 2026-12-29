"""CLI composition root, dispatch table, and unified `TcoError` handling."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence

from tco.cli.context import (
    CliDependencies,
    CliResult,
    configure_utf8_streams,
    default_dependencies,
    emit_output,
)
from tco.cli.handlers_meta import (
    handle_audit_skill,
    handle_check_matrices,
    handle_demo,
    handle_inspect_diff,
    handle_install,
)
from tco.cli.handlers_run import (
    handle_add_case,
    handle_add_chg,
    handle_add_loop,
    handle_add_req,
    handle_gate,
    handle_init,
    handle_loopback,
    handle_mark_blocked,
    handle_render,
    handle_run_case,
    handle_set_layers,
    handle_set_scope,
    handle_status,
    handle_teardown,
    handle_validate,
    handle_waive,
)
from tco.cli.parsers import build_parser
from tco.core.constants import ExitCode
from tco.core.errors import TcoError

logger = logging.getLogger(__name__)

CliHandler = Callable[[argparse.Namespace, CliDependencies], CliResult]

HANDLER_MAP: dict[str, CliHandler] = {
    "audit-skill": handle_audit_skill,
    "install": handle_install,
    "check-matrices": handle_check_matrices,
    "inspect-diff": handle_inspect_diff,
    "demo": handle_demo,
    "init": handle_init,
    "add-req": handle_add_req,
    "add-chg": handle_add_chg,
    "set-layers": handle_set_layers,
    "set-scope": handle_set_scope,
    "add-case": handle_add_case,
    "add-loop": handle_add_loop,
    "validate": handle_validate,
    "run-case": handle_run_case,
    "mark-blocked": handle_mark_blocked,
    "loopback": handle_loopback,
    "teardown": handle_teardown,
    "waive": handle_waive,
    "gate": handle_gate,
    "render": handle_render,
    "status": handle_status,
}


def _configure_logging(*, verbose: bool, as_json: bool) -> None:
    if verbose:
        logging.basicConfig(
            level=logging.DEBUG,
            format="%(levelname)s %(name)s: %(message)s",
            stream=sys.stderr,
            force=True,
        )
    elif as_json:
        # Keep stdout and stderr strictly pure JSON for automated CLI callers.
        logging.basicConfig(level=logging.CRITICAL + 1, handlers=[logging.NullHandler()], force=True)
    else:
        logging.basicConfig(
            level=logging.WARNING,
            format="%(levelname)s %(name)s: %(message)s",
            stream=sys.stderr,
            force=True,
        )


def _emit_error(error: TcoError, *, as_json: bool) -> None:
    if as_json:
        sys.stderr.write(json.dumps(error.to_dict(), ensure_ascii=False, indent=2) + "\n")
    else:
        sys.stderr.write(f"{error}\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    deps: CliDependencies | None = None,
) -> int:
    """Parse arguments, dispatch to a handler, and return a deterministic exit code."""
    configure_utf8_streams()
    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else int(ExitCode.VALIDATION_ERROR)

    as_json = bool(getattr(args, "json", False))
    _configure_logging(verbose=bool(getattr(args, "verbose", False)), as_json=as_json)
    resolved_deps = deps if deps is not None else default_dependencies()
    handler = HANDLER_MAP.get(args.subcommand)
    if handler is None:
        err_msg = f"Unknown subcommand: {args.subcommand}"
        sys.stderr.write(err_msg + "\n")
        return int(ExitCode.VALIDATION_ERROR)

    try:
        exit_code, payload, human_text = handler(args, resolved_deps)
    except TcoError as exc:
        logger.debug("Handled TcoError code=%s exit=%d", exc.code, exc.exit_code)
        _emit_error(exc, as_json=as_json)
        return int(exc.exit_code)
    except OSError as exc:
        logger.error("Unexpected OS error during '%s': %s", args.subcommand, exc)
        wrapped = TcoError(
            f"OS error during '{args.subcommand}': {exc}",
            code="IO_ERROR",
            exit_code=int(ExitCode.IO_OR_RUNTIME_ERROR),
        )
        _emit_error(wrapped, as_json=as_json)
        return int(ExitCode.IO_OR_RUNTIME_ERROR)

    emit_output(payload, human_text, as_json=as_json)
    return int(exit_code)


__all__ = ["HANDLER_MAP", "build_parser", "main"]
