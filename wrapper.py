import logging
import os
from functools import wraps

import click
from core import cli, validate
from multiprocessing import freeze_support
from dotenv import load_dotenv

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
        ctx.exit()

    return
    validate(*args, **kwargs)


command.callback = wrapper


if __name__ == "__main__":
    freeze_support()
    cli()
