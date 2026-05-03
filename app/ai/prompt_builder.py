from __future__ import annotations

from pathlib import Path

from app.reference_docs import SESIP_CATEGORIES, SESIP_SCOPE_AREAS, reference_artifact_paths


def _existing_flawfinder_artifacts(config) -> list[Path]:
    artifacts = getattr(config.ai, "flawfinder_evidence_artifacts", []) or []
    return [path for path in artifacts if path.exists()]


def build_first_pass_context(output_dirs: dict[str, Path], config) -> dict:
    references = reference_artifact_paths(output_dirs)
    flawfinder_artifacts = _existing_flawfinder_artifacts(config)
    return {
        "project_root": str(config.project.root),
        "language": config.project.language,
        "enabled_tools": list(config.enabled_tools().keys()),
        "flawfinder_first": "flawfinder" in config.enabled_tools(),
        "normalized_findings_path": str(output_dirs["normalized"] / "findings_merged.json"),
        "logs_dir": str(output_dirs["logs"]),
        "reference_files": {key: str(value) for key, value in references.items() if key != "directory"},
        "flawfinder_evidence_artifacts": [str(path) for path in flawfinder_artifacts],
        "sesip_categories": SESIP_CATEGORIES,
        "sesip_scope_areas": SESIP_SCOPE_AREAS,
        "analysis_constraints": [
            "Separate observed facts, inferences, and hypotheses.",
            "Do not guess missing implementation details. Use not_visible or unclear instead.",
            "Map first-review findings to both technical categories and SESIP context.",
            "Stage 2B may only validate Stage 2A findings and must not add new vulnerabilities.",
        ],
    }


def build_source_recheck_context(config) -> dict:
    return {
        "project_root": str(config.project.root),
        "language": config.project.language,
        "chunk_size": config.ai.chunk_size,
    }


def build_first_pass_prompt(output_dirs: dict[str, Path], config) -> str:
    findings_path = output_dirs["normalized"] / "findings_merged.json"
    logs_dir = output_dirs["logs"]
    raw_reports = output_dirs["raw_reports"]
    references = reference_artifact_paths(output_dirs)
    flawfinder_artifacts = _existing_flawfinder_artifacts(config)
    artifact_lines = [f"- Additional flawfinder evidence artifact: {path}" for path in flawfinder_artifacts]
    return "\n".join(
        [
            "# First-Pass Review Prompt",
            "",
            f"You are running inside {config.ai.provider}.",
            "Stage 2 is mandatory two-step first review:",
            "1. Stage 2A main review",
            "2. Stage 2B false-positive / hallucination review",
            "",
            "Use these fixed inputs:",
            f"- Project root: {config.project.root}",
            f"- Normalized findings: {findings_path}",
            f"- Logs directory: {logs_dir}",
            f"- Raw reports directory: {raw_reports}",
            f"- Initial prompt reference: {references['initial_prompt']}",
            f"- False-positive prompt reference: {references['false_positive_prompt']}",
            f"- SESIP reference excerpt: {references['sesip_test_plan_excerpt']}",
            f"- Reference index: {references['reference_index']}",
            *artifact_lines,
            "",
            "Constraints:",
            "- Treat the DOCX/PDF extracts as mandatory review inputs, not optional attachments.",
            "- Separate observed facts, inferences, and hypotheses.",
            "- If the repository does not prove a claim, write `not_visible` or `unclear` rather than guessing.",
            "- Stage 2B may only evaluate findings produced by Stage 2A; it must not invent new findings.",
            "",
            "Official outputs after Stage 2B:",
            f"- {output_dirs['ai_round1'] / 'detailed_review_round1.md'}",
            f"- {output_dirs['ai_round1'] / 'issue_list_round1.json'}",
            f"- {output_dirs['ai_round1'] / 'false_positive_review.json'}",
            f"- {output_dirs['ai_round1'] / 'high_risk_targets.json'}",
        ]
    )


def build_first_pass_main_prompt(output_dirs: dict[str, Path], config) -> str:
    references = reference_artifact_paths(output_dirs)
    return "\n".join(
        [
            "# First-Pass Review Prompt - Stage 2A Main Review",
            "",
            f"You are running inside {config.ai.provider}.",
            "Use the initial prompt template and SESIP excerpt to generate provisional first-review findings.",
            f"- Normalized findings: {output_dirs['normalized'] / 'findings_merged.json'}",
            f"- Logs directory: {output_dirs['logs']}",
            f"- Initial prompt reference: {references['initial_prompt']}",
            f"- SESIP excerpt: {references['sesip_test_plan_excerpt']}",
            "",
            "Requirements:",
            "- Enforce explicit Observed Facts / Inferences / Hypotheses.",
            "- Every finding must cite file paths, symbols when visible, line numbers, and evidence snippets.",
            "- Map each finding to both a technical category and a SESIP category/context.",
            "- If scope or implementation details are not visible, say `not_visible` or `unclear`.",
            "- Produce provisional findings only; Stage 2B will validate them.",
        ]
    )


def build_first_pass_false_positive_prompt(output_dirs: dict[str, Path], config) -> str:
    references = reference_artifact_paths(output_dirs)
    return "\n".join(
        [
            "# First-Pass Review Prompt - Stage 2B False-Positive Review",
            "",
            f"You are running inside {config.ai.provider}.",
            "Validate only the provisional findings from Stage 2A using the false-positive template and SESIP context.",
            f"- False-positive prompt reference: {references['false_positive_prompt']}",
            f"- SESIP excerpt: {references['sesip_test_plan_excerpt']}",
            "",
            "Requirements:",
            "- Do not add new vulnerabilities.",
            "- For each provisional finding, return confirmed / partially_supported / false_positive / hallucination.",
            "- Downgrade any claim that lacks direct repository evidence.",
            "- Final `high_risk_targets.json` may only include findings retained after this review.",
        ]
    )


def build_source_recheck_prompt(output_dirs: dict[str, Path], config) -> str:
    return "\n".join(
        [
            "# Source Recheck Prompt",
            "",
            f"You are running inside {config.ai.provider}.",
            "Use only the validated Stage 2 findings and retained high-risk targets for focused source re-review.",
            f"- Validated round1 findings: {output_dirs['ai_round1'] / 'issue_list_round1.json'}",
            f"- False-positive review trace: {output_dirs['ai_round1'] / 'false_positive_review.json'}",
            f"- High risk targets: {output_dirs['ai_round1'] / 'high_risk_targets.json'}",
            f"- Project root: {config.project.root}",
            "",
            "Tasks:",
            "1. Read the key files/functions/modules in focused segments.",
            "2. Find additional issues in logic, boundaries, resources, concurrency, injection, and memory safety.",
            "3. Produce `source_recheck_report.md` and `issue_list_source_recheck.json`.",
        ]
    )


def build_blind_review_prompt(output_dirs: dict[str, Path], config, perspective: str) -> str:
    references = reference_artifact_paths(output_dirs)
    return "\n".join(
        [
            f"# Blind Review Prompt - {perspective.title()}",
            "",
            f"You are running inside {config.ai.provider}.",
            "Perform an independent code review without reusing prior vulnerability conclusions.",
            f"- Normalized findings: {output_dirs['normalized'] / 'findings_merged.json'}",
            f"- Project root: {config.project.root}",
            f"- Perspective: {perspective}",
            f"- SESIP reference excerpt: {references['sesip_test_plan_excerpt']}",
            "",
            "Rules:",
            "- You may reuse file scope, module scope, and SESIP classification dimensions.",
            "- Do not rely on Stage 2 conclusions as proof.",
            "",
            "Tasks:",
            "1. Review source code segments independently.",
            "2. Focus on overlooked vulnerabilities and combined risks.",
            "3. Produce a round-specific Markdown report and append structured findings.",
        ]
    )
