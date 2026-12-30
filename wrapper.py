import builtins
import io
import json
import logging
import os
import pickle
import re
from functools import wraps, partial
from multiprocessing import freeze_support
import pathlib
from unittest.mock import patch

import click
import requests
import yaml
from dotenv import load_dotenv

from cdisc_rules_engine.enums.default_file_paths import DefaultFilePaths
from core import cli, load_custom_dotenv

from os.path import join

command_validate = cli.commands.get("validate", None)
if not command_validate:
    logger = logging.getLogger("validator")
    logger.error("Could not fetch validate command")
    exit(2)

original_validate = command_validate.callback

original_open = builtins.open

command_update_cache = cli.commands.get("update-cache", None)
if not command_update_cache:
    logger = logging.getLogger("validator")
    logger.error("Could not fetch update command")
    exit(2)

original_update_cache = command_update_cache.callback

API_URL = "http://api.clinline.org/packages"


def load_token(token: str | None, dotenv_path: str) -> str | None:
    if token is None:
        load_dotenv(dotenv_path)
        token = os.getenv("CLINLINE_TOKEN")

    return token


def request_data(token: str, path: str, logger, ctx) -> dict:
    response = requests.get(f"{path}", headers={"Authorization": f"Bearer {token}"})

    if response.status_code < 200 or response.status_code > 299:
        logger.error(
            f"ClinLine API responded with error statuscode: {response.status_code}"
        )
        logger.error(f"With message: {response.text}")
        ctx.exit(2)

    return response.json()


click.option(
    "-t",
    "--token",
    type=str,
    default=None,
    required=False,
    help=(
        "When running the Wrapper, the JWT token given by ClinLine is expected as a parameter. "
        "It can be given as an option with: -t, --token "
        "or can also be loaded into the function with a .env with CLINLINE_TOKEN={token}"
    ),
)(command_validate)


@wraps(original_validate)
@click.pass_context
def wrap_validate(
    ctx: click.Context, *args, token: str | None, dotenv_path: str, **kwargs
):
    logger = logging.getLogger("validator")
    token = load_token(token, dotenv_path)

    if not token:
        logger.warning(
            "No API key found with either -t {token}, --token {token} or in defined environment with key CLINLINE_TOKEN"
        )
        logger.warning("Running original validate without ClinLine functionalities.")
        return ctx.invoke(original_validate, *args, dotenv_path=dotenv_path, **kwargs)

    memory_data = request_data(token, API_URL, logger, ctx)

    memory_data_keys = memory_data.keys()

    if "dictionary" not in memory_data_keys or "rules" not in memory_data_keys:
        logger.error(
            "ClinLine API responded with code 200 but received no dictionary or rules"
        )
        ctx.exit(2)

    cache: str | None = kwargs.get("cache", None)
    if not cache:
        cache = DefaultFilePaths.CACHE.value

    cache_path: str = os.path.join(os.path.dirname(__file__), cache)

    rule_path = join(cache_path, DefaultFilePaths.RULES_CACHE_FILE.value)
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
    memory_data: dict[str, dict[str, str]],
):
    # Not defining any functions inside of this function
    # Would be easier to write, but it feels like AI so I dont like it in my code.
    targets = {
        os.path.abspath(
            join(DefaultFilePaths.CACHE.value, DefaultFilePaths.RULES_DICTIONARY.value)
        ): "dictionary",
        target: "rules",
    }

    if not isinstance(file, (str, bytes, os.PathLike)):
        return original_open(
            file, mode, buffering, encoding, errors, newline, closefd, opener
        )

    path = os.path.abspath(os.fsdecode(file))

    if path not in targets.keys() or mode not in ["r", "rt", "tr", "rb", "br"]:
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
        logger = logging.getLogger("validator")

        current_target = targets.get(path, "")
        inject_data = memory_data.get(current_target, None)

        if inject_data is None:
            logger.error(f"Could not retrieve injectable data to inject into {target}")
            exit(2)

        actual_encoding = getattr(origin_file, "encoding", None) or "utf-8"

        match extension:
            case ".pkl":
                origin_data = pickle.load(origin_file)
            case ".json":
                origin_data = json.load(origin_file)
            case ".yml" | ".yaml":
                origin_data = yaml.safe_load(origin_file)

        if not isinstance(origin_data, dict):
            logger.error(f"Could not inject ClinLine rules into {target}")
            exit(2)

        if current_target == "dictionary":
            for key, value in inject_data.items():
                if origin_data.get(key, None):
                    origin_data[key].extend(value)
                else:
                    origin_data[key] = value
        else:
            origin_data.update(inject_data)

        # Before anyone says anything, should not be unsafe any check would be unreachable code at this point
        # Though if any changes are made do check if this is still true
        match extension:
            case ".pkl":
                serialized = pickle.dumps(origin_data)
            case ".json":
                serialized = json.dumps(origin_data).encode(actual_encoding)
            case ".yml" | ".yaml":
                serialized = yaml.safe_dump(origin_data).encode(actual_encoding)

        stream = io.BytesIO(serialized)
        if "b" in mode:
            return stream

        return io.TextIOWrapper(
            stream, encoding=encoding, errors=errors, newline=newline
        )


click.option(
    "-t",
    "--token",
    type=str,
    default=None,
    required=False,
    help=(
        "When running the Wrapper, the JWT token given by ClinLine is expected as a parameter. "
        "It can be given as an option with: -t, --token "
        "or can also be loaded into the function with a .env with CLINLINE_TOKEN={token}"
    ),
)(command_update_cache)

click.option(
    "-dep",
    "--dotenv-path",
    required=False,
    help="Path to .env file containing custom dotenv values",
    callback=load_custom_dotenv,
)(command_update_cache)

click.option(
    "-uc",
    "--update-clinline",
    default="y",
    help="Update ClinLine related packages (default 'y' to enable, 'n' to disable or 'o' for only ClinLine packages)",
)(command_update_cache)


@wraps(original_update_cache)
@click.pass_context
def wrap_update(
    ctx: click.Context,
    *args,
    token: str | None,
    dotenv_path: str,
    update_clinline: str,
    cache_path: str,
    **kwargs,
):
    should_update_clinline = update_clinline.lower() in ("y", "yes", "o", "only")
    should_only_update_clinlie = update_clinline.lower() in ("o", "only")

    if not should_update_clinline:
        return ctx.invoke(original_update_cache, *args, **kwargs)

    validation_package_directory = os.path.join(cache_path, "validation_packages")
    logger = logging.getLogger("validator")
    token = load_token(token, dotenv_path)
    if not token:
        logger.error("No ClinLine token provided")
        ctx.exit(2)

    logger.debug("token loaded, trying API request")
    response = request_data(token, API_URL + "/update", logger, ctx)

    data: dict[str, dict[str, list]] = response.get("validation_packages", None)
    if not data:
        logger.error("No data inside of ClinLine API response")
        ctx.exit(2)

    logger.debug("Data loaded, saving data into cache")
    for key, value in data.items():
        file_name = re.sub(r"[^a-zA-Z0-9_-]", "", key)
        with open(f"{validation_package_directory}/{file_name}.pkl", "wb") as f:
            pickle.dump({key: value}, f)
            logger.debug(
                f"Wrote package: {key} to {validation_package_directory}/{file_name}.pkl"
            )

    logger.info("ClinLine package update finished.")
    if not should_only_update_clinlie:
        logger.debug("Starting base update")
        return ctx.invoke(original_update_cache, *args, cache_path=cache_path, **kwargs)

    logger.debug("Exiting")

    # To satisfy my IDE
    return None


command_validate.callback = wrap_validate
command_update_cache.callback = wrap_update

if __name__ == "__main__":
    freeze_support()
    cli()
