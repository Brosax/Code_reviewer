from __future__ import annotations

from pathlib import Path

import yaml

from app.models import (
    AIConfig,
    FirstReviewReferenceDocsConfig,
    OutputConfig,
    ProjectConfig,
    ReferenceDocsConfig,
    ReviewConfig,
    ToolConfig,
)


SUPPORTED_TOOLS = {
    "cppcheck",
    "flawfinder",
    "splint",
    "cppdepend",
    "coverity",
}


class ConfigError(ValueError):
    """Raised when review configuration is invalid."""


def _require_mapping(section: object, name: str) -> dict:
    if not isinstance(section, dict):
        raise ConfigError(f"Config section '{name}' must be a mapping.")
    return section


def _to_path(base_dir: Path, raw_value: object) -> Path | None:
    if raw_value in (None, ""):
        return None
    path = Path(str(raw_value))
    if path.is_absolute():
        return path
    return (base_dir / path).resolve()


def _to_paths(base_dir: Path, raw_value: object, field_name: str) -> list[Path]:
    if raw_value in (None, ""):
        return []
    if not isinstance(raw_value, list):
        raise ConfigError(f"{field_name} must be a list when provided.")
    resolved: list[Path] = []
    for item in raw_value:
        path = _to_path(base_dir, item)
        if path is None:
            continue
        resolved.append(path)
    return resolved


def load_config(config_path: str | Path) -> ReviewConfig:
    config_file = Path(config_path).resolve()
    if not config_file.exists():
        raise ConfigError(f"Config file not found: {config_file}")

    with config_file.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    root = _require_mapping(raw, "root")
    project_section = _require_mapping(root.get("project"), "project")
    tools_section = _require_mapping(root.get("tools"), "tools")
    ai_section = _require_mapping(root.get("ai"), "ai")
    output_section = _require_mapping(root.get("output"), "output")
    reference_docs_section = _require_mapping(root.get("reference_docs"), "reference_docs")
    first_review_refs_section = _require_mapping(reference_docs_section.get("first_review"), "reference_docs.first_review")

    project = ProjectConfig(
        root=_to_path(config_file.parent, project_section.get("root")) or config_file.parent,
        language=str(project_section.get("language", "c_cpp")),
        build_info=_to_path(config_file.parent, project_section.get("build_info")),
        project_info=_to_path(config_file.parent, project_section.get("project_info")),
    )

    tools: dict[str, ToolConfig] = {}
    for name, payload in tools_section.items():
        if name not in SUPPORTED_TOOLS:
            raise ConfigError(f"Unsupported tool '{name}'.")
        data = _require_mapping(payload, f"tools.{name}")
        tools[name] = ToolConfig(
            enabled=bool(data.get("enabled", False)),
            mode=str(data.get("mode", "import")),
            report_path=_to_path(config_file.parent, data.get("report_path")),
        )

    missing_tools = SUPPORTED_TOOLS.difference(tools)
    for name in missing_tools:
        tools[name] = ToolConfig(enabled=False, mode="import", report_path=None)

    ai = AIConfig(
        provider=str(ai_section.get("provider", "heuristic")),
        model=str(ai_section.get("model", "heuristic-v1")),
        chunk_size=int(ai_section.get("chunk_size", 220)),
        blind_review_rounds=int(ai_section.get("blind_review_rounds", 0)),
        temperature=float(ai_section.get("temperature", 0.1)),
        max_tokens=int(ai_section.get("max_tokens", 4000)),
        flawfinder_evidence_artifacts=_to_paths(
            config_file.parent,
            ai_section.get("flawfinder_evidence_artifacts"),
            "ai.flawfinder_evidence_artifacts",
        ),
    )

    output_dir = _to_path(config_file.parent, output_section.get("dir"))
    if output_dir is None:
        raise ConfigError("output.dir is required.")

    output = OutputConfig(dir=output_dir)
    reference_docs = ReferenceDocsConfig(
        first_review=FirstReviewReferenceDocsConfig(
            initial_prompt_docx=_to_path(config_file.parent, first_review_refs_section.get("initial_prompt_docx")),
            false_positive_prompt_docx=_to_path(config_file.parent, first_review_refs_section.get("false_positive_prompt_docx")),
            sesip_test_plan_pdf=_to_path(config_file.parent, first_review_refs_section.get("sesip_test_plan_pdf")),
        )
    )
    config = ReviewConfig(project=project, tools=tools, ai=ai, output=output, reference_docs=reference_docs)
    validate_config(config)
    return config


def validate_config(config: ReviewConfig) -> None:
    if not config.project.root.exists():
        raise ConfigError(f"project.root does not exist: {config.project.root}")
    if not config.enabled_tools():
        raise ConfigError("At least one tool must be enabled.")
    for name, tool in config.enabled_tools().items():
        if tool.mode != "import":
            raise ConfigError(f"Tool '{name}' uses unsupported mode '{tool.mode}'. Only 'import' is implemented.")
        if tool.report_path is None:
            raise ConfigError(f"Tool '{name}' is enabled but missing report_path.")
        if not tool.report_path.exists():
            raise ConfigError(f"Report for tool '{name}' not found: {tool.report_path}")
    first_review_refs = config.reference_docs.first_review
    required_refs = {
        "reference_docs.first_review.initial_prompt_docx": first_review_refs.initial_prompt_docx,
        "reference_docs.first_review.false_positive_prompt_docx": first_review_refs.false_positive_prompt_docx,
        "reference_docs.first_review.sesip_test_plan_pdf": first_review_refs.sesip_test_plan_pdf,
    }
    for name, path in required_refs.items():
        if path is None:
            raise ConfigError(f"{name} is required.")
        if not path.exists():
            raise ConfigError(f"Reference document not found for {name}: {path}")
