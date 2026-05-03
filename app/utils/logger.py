from __future__ import annotations

from pathlib import Path


class PipelineLogger:
    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def info(self, message: str) -> None:
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(message + "\n")

    def warning(self, message: str) -> None:
        self.info(f"WARNING: {message}")

    def error(self, message: str) -> None:
        self.info(f"ERROR: {message}")
