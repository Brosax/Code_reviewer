from __future__ import annotations

from app.adapters import build_adapter
from app.config import ReviewConfig
from app.models import ToolMetadata
from app.parsers.normalizer import normalize_findings
from app.reference_docs import prepare_first_review_reference_bundle


class Collector:
    def __init__(self, config: ReviewConfig, output_dirs: dict[str, object], logger) -> None:
        self.config = config
        self.output_dirs = output_dirs
        self.logger = logger

    def collect(self) -> tuple[list[dict], list[ToolMetadata]]:
        normalized: list[dict] = []
        tool_runs: list[ToolMetadata] = []

        prepare_first_review_reference_bundle(self.config, self.output_dirs, self.logger)

        for name, tool_config in self.config.enabled_tools().items():
            adapter = build_adapter(name, self.config.project.root, self.output_dirs)
            raw_artifact = adapter.import_report(tool_config.report_path)
            parsed = adapter.parse(raw_artifact)
            tool_runs.append(adapter.get_metadata(raw_artifact))
            normalized.extend(normalize_findings(name, parsed, self.config.project.root))
            self.logger.info(f"Imported {len(parsed)} findings from {name}.")

        normalized.sort(key=lambda item: (item["file"], item["line"], item["id"]))
        return normalized, tool_runs
