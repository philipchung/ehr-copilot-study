"""Lightweight entrypoint for the study-app command and python -m study_app."""

from __future__ import annotations


def main() -> None:
    # Spawned workers import this module before Uvicorn starts its heartbeat.
    from study_app.cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
