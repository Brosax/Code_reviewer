from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SEVERITY_ORDER = {
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


@dataclass(slots=True)
class ProjectConfig:
    root: Path
    language: str
    build_info: Path | None = None
    project_info: Path | None = None


@dataclass(slots=True)
class FirstReviewReferenceDocsConfig:
    initial_prompt_docx: Path
    false_positive_prompt_docx: Path
    sesip_test_plan_pdf: Path


@dataclass(slots=True)
class ReferenceDocsConfig:
    first_review: FirstReviewReferenceDocsConfig


@dataclass(slots=True)
class ToolConfig:
    enabled: bool
    mode: str
    report_path: Path | None = None


@dataclass(slots=True)
class AIConfig:
    provider: str
    model: str
    chunk_size: int = 220
    blind_review_rounds: int = 0
    temperature: float = 0.1
    max_tokens: int = 4000
    flawfinder_evidence_artifacts: list[Path] = field(default_factory=list)


@dataclass(slots=True)
class OutputConfig:
    dir: Path


@dataclass(slots=True)
class ReviewConfig:
    project: ProjectConfig
    tools: dict[str, ToolConfig]
    ai: AIConfig
    output: OutputConfig
    reference_docs: ReferenceDocsConfig

    def enabled_tools(self) -> dict[str, ToolConfig]:
        return {name: tool for name, tool in self.tools.items() if tool.enabled}


@dataclass(slots=True)
class ToolMetadata:
    tool: str
    report_path: str
    report_format: str
    imported_at: str
    warnings: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RawArtifact:
    tool: str
    source_path: Path
    copied_path: Path
    report_format: str
    content: str


@dataclass(slots=True)
class Finding:
    id: str
    tool: str
    rule_id: str
    title: str
    severity: str
    category: str
    file: str
    line: int
    function: str | None
    snippet: str | None
    message: str
    confidence: float
    raw_ref: str

    def severity_rank(self) -> int:
        return SEVERITY_ORDER.get(self.severity, 0)


@dataclass(slots=True)
class AiFinding(Finding):
    source_stage: str = "round1"
    reasoning_summary: str = ""
    fix_suggestion: str = ""
    evidence_refs: list[str] = field(default_factory=list)
    suspected_false_positive: bool = False


@dataclass(slots=True)
class MergedFinding:
    id: str
    title: str
    category: str
    file: str
    line: int
    function: str | None
    final_severity: str
    final_confidence: float
    fix_priority: str
    status: str
    message: str
    snippet: str | None
    fix_suggestion: str
    sources: list[str]
    evidence: list[str]
    dedup_group_id: str


@dataclass(slots=True)
class SourceChunk:
    file: str
    start_line: int
    end_line: int
    content: str
    focus_line: int
    function: str | None = None


@dataclass(slots=True)
class StageStatus:
    name: str
    status: str
    message: str = ""
    output_files: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RunManifest:
    run_id: str
    started_at: str
    finished_at: str | None = None
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    tool_runs: list[ToolMetadata] = field(default_factory=list)
    stage_status: list[StageStatus] = field(default_factory=list)
    artifacts: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)


@dataclass(slots=True)
class AiResponse:
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Round1Result:
    summary: str
    findings: list[AiFinding]
    high_risk_targets: list[dict[str, Any]]
    false_positive_reviews: list[dict[str, Any]] = field(default_factory=list)
    provisional_findings: list[AiFinding] = field(default_factory=list)


@dataclass(slots=True)
class SourceReviewResult:
    summary: str
    findings: list[AiFinding]


def dataclass_to_dict(value: Any) -> Any:
    return _serialize(value)
