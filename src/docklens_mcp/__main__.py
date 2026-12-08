"""Set up stdio before importing the SDK, Docker, or any diagnostic modules."""

import logging
import sys
from io import TextIOWrapper


def main() -> None:
    if isinstance(sys.stderr, TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.WARNING,
        format="%(levelname)s [%(name)s] %(message)s",
        force=True,
    )
    logging.captureWarnings(True)

    from docklens_mcp.server import run

    run()


if __name__ == "__main__":
    main()
