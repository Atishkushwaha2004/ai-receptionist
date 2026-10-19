"""Loads .env and tells you (in the terminal) exactly which file the server is using."""
import logging
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

logger = logging.getLogger(__name__)

HERE = Path(__file__).resolve().parent
MISNAMED = (".env.txt", "env.txt", "env", "_env")  # typical Windows / download mistakes
ENV_PATH = ""


def load_env():
    """Same lookup python-dotenv always did: starts in backend/app and walks UP the folders."""
    global ENV_PATH
    ENV_PATH = find_dotenv()
    load_dotenv(ENV_PATH or None, override=True)


def report_env():
    logger.info(".env in use: %s", ENV_PATH or "NONE FOUND (only system environment variables)")
    folders = [HERE, *HERE.parents]

    unused = [str(d / ".env") for d in folders if (d / ".env").is_file() and str(d / ".env") != ENV_PATH]
    if unused:
        logger.warning("These .env files exist but are NOT used (edit the one above): %s", ", ".join(unused))

    for folder in folders[:4]:  # backend/app, backend, project root, the folder around it
        for name in MISNAMED:
            if (folder / name).is_file():
                logger.warning("Found %s - the file must be named exactly '.env' (no .txt)", folder / name)
