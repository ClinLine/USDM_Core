import logging
import os
import click

from functools import wraps, partial
from core import cli, validate
from multiprocessing import freeze_support
from dotenv import load_dotenv
import builtins
import io
from unittest.mock import patch

command = cli.commands["validate"]
original = command.callback

click.option(
    "-t",
    "--token",
    type=str | None,
    default=None,
    help=(
        "When running the Wrapper, the JWT token given by ClinLine is expected as a parameter,\n"
        "It can be given as an option with:  -t {token} or --token {token}.\n"
        "Or can also be loaded into the function with a .env with CLINLINE_TOKEN={token}"
    ),
)(command)


@wraps(original)
def wrapper(*args, ctx: click.Context, token: str | None, dotenv_path: str, **kwargs):
    logger = logging.getLogger("validator")

    if token is None:
        load_dotenv(dotenv_path)
        token = os.getenv("CLINLINE_TOKEN")

    if token is None:
        logger.error(
            "No API key found with either -t {token}, --token {token} or in .env with CLINLINE_TOKEN"
        )
        ctx.exit(2)

    # API CALL HERE

    target = os.path.abspath("resources/cache/rules.pkl")
    memory_data = {}

    with patch(
        "builtins.open",
        partial(
            _intercept_open,
            target=target,
            memory_data=memory_data,
        ),
    ):
        validate(*args, **kwargs)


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
    target,
    memory_data,
):
    path = os.path.abspath(os.fsdecode(file))
    if path == target:
        stream = io.BytesIO(memory_data)

        if "b" in mode:
            return stream

        return io.TextIOWrapper(
            stream, encoding=encoding, errors=errors, newline=newline
        )

    return builtins.open(
        file, mode, buffering, encoding, errors, newline, closefd, opener
    )


command.callback = wrapper

if __name__ == "__main__":
    freeze_support()
    cli()
