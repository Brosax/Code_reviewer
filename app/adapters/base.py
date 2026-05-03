from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path

from app.models import RawArtifact, ToolMetadata, utc_now_iso


class BaseToolAdapter(ABC):
    tool_name = "base"
    report_format = "unknown"

    def __init__(self, project_root: Path, output_dirs: dict[str, Path]) -> None:
        self.project_root = Path(project_root)
        self.output_dirs = output_dirs
        self.warnings: list[str] = []

    def import_report(self, path: Path | None) -> RawArtifact:
        if path is None:
            raise ValueError(f"Missing report path for {self.tool_name}.")
        source = path.resolve()
        destination_dir = self.output_dirs["raw_reports"] / self.tool_name
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = (destination_dir / path.name).resolve()
        if source != destination:
            shutil.copy2(source, destination)
        content = destination.read_text(encoding="utf-8")
        return RawArtifact(
            tool=self.tool_name,
            source_path=source,
            copied_path=destination,
            report_format=self.report_format,
            content=content,
        )

    def get_metadata(self, raw_artifact: RawArtifact) -> ToolMetadata:
        return ToolMetadata(
            tool=self.tool_name,
            report_path=str(raw_artifact.copied_path),
            report_format=self.report_format,
            imported_at=utc_now_iso(),
            warnings=list(self.warnings),
        )

    @abstractmethod
    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        raise NotImplementedError
