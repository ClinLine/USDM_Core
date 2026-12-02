import builtins
import io
import json
import logging
import os
import pathlib
import pickle
from functools import wraps, partial
from multiprocessing import freeze_support
from unittest.mock import patch

import click
import yaml
from dotenv import load_dotenv

from cdisc_rules_engine.enums.default_file_paths import DefaultFilePaths
from core import cli

command_validate = cli.commands["validate"]
original_validate = command_validate.callback

original_open = builtins.open


click.option(
    "-t",
    "--token",
    type=str,
    default=None,
    required=False,
    help=(
        "When running the Wrapper, the JWT token given by ClinLine is expected as a parameter,\n"
        "It can be given as an option with:  -t {token} or --token {token}.\n"
        "Or can also be loaded into the function with a .env with CLINLINE_TOKEN={token}"
    ),
)(command_validate)


@wraps(original_validate)
@click.pass_context
def wrap_validate(
    ctx: click.Context, *args, token: str | None, dotenv_path: str, **kwargs
):
    logger = logging.getLogger("validator")

    if token is None:
        load_dotenv(dotenv_path)
        token = os.getenv("CLINLINE_TOKEN")

    if token is None:
        logger.error(
            "No API key found with either -t {token}, --token {token} or in defined environment with key CLINLINE_TOKEN"
        )
        ctx.exit(2)

    # TODO: API CALL HERE
    memory_data: dict[str, str] = {}

    rule_path = DefaultFilePaths.RULES_CACHE_FILE.value
    local_rules_path: tuple | None = kwargs.get("local_rules", None)
    if local_rules_path:
        if len(local_rules_path) > 0:
            rule_path = local_rules_path[0]

    target = os.path.abspath(rule_path)

    with patch(
        "builtins.open",
        partial(
            _intercept_open,
            target=target,
            memory_data=memory_data,
        ),
    ):
        return ctx.invoke(original_validate, *args, dotenv_path=dotenv_path, **kwargs)


def _intercept_open(
    file,
    mode="r",
    buffering=-1,
    encoding=None,
    errors=None,
    newline=None,
    closefd=True,
    opener=None,
    *,
    target: str,
    memory_data: dict[str, str],
):
    # Not defining any functions inside of this function
    # Would be easier to write, but it feels like AI so I dont like it in my code.

    if not isinstance(file, (str, bytes, os.PathLike)):
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    path = os.path.abspath(os.fsdecode(file))

    if path != target and mode not in ["r", "rt", "tr", "rb", "br"]:
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    extension = pathlib.Path(path).suffix

    if extension not in [".pkl", ".json", ".yml", ".yaml"]:
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    if extension == ".pkl" and "b" not in mode:
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    with original_open(
        file, mode, buffering, encoding, errors, newline, closefd, opener
    ) as origin_file:

        actual_encoding = getattr(origin_file, "encoding", None) or "utf-8"

        match extension:
            case ".pkl":
                origin_data = pickle.load(origin_file)
            case "json":
                origin_data = json.load(origin_file)
            case ".yml" | ".yaml":
                origin_data = yaml.safe_load(origin_file)
            case _:
                origin_data = None

        if not isinstance(origin_data, dict):
            logger = logging.getLogger("validator")
            logger.warning(f"Could not inject ClinLine rules into {target}")

            return original_open(
                file, mode, buffering, encoding, errors, newline, closefd, opener
            )

        origin_data.update(memory_data)

        # Before anyone says anything, should not be unsafe any check would be unreachable code at this point
        # Though if any changes are made do check if this is still true
        match extension:
            case ".pkl":
                serialized = pickle.dumps(origin_data)
            case "json":
                serialized = json.dumps(origin_data).encode(actual_encoding)
            case ".yml" | ".yaml":
                serialized = yaml.safe_dump(origin_data).encode(actual_encoding)

        stream = io.BytesIO(serialized)
        if "b" in mode:
            return stream

        return io.TextIOWrapper(
            stream, encoding=encoding, errors=errors, newline=newline
        )


command_validate.callback = wrap_validate

if __name__ == "__main__":
    freeze_support()
    cli()
