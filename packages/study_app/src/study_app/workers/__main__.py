"""Worker entrypoint."""

from __future__ import annotations

from study_app.cli import run_worker


def main() -> None:
    run_worker()


if __name__ == "__main__":
    main()
