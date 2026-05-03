from __future__ import annotations

from app.ai.prompt_builder import (
    build_first_pass_context,
    build_first_pass_false_positive_prompt,
    build_first_pass_main_prompt,
    build_first_pass_prompt,
)
from app.models import dataclass_to_dict
from app.utils.fileops import load_json, write_text


class FirstReviewEngine:
    def __init__(self, provider, output_dirs, logger) -> None:
        self.provider = provider
        self.output_dirs = output_dirs
        self.logger = logger

    def run(self, findings: list[dict], config) -> dict:
        context = build_first_pass_context(self.output_dirs, config)
        prompts_dir = self.output_dirs["ai_analysis"] / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        write_text(prompts_dir / "round1_prompt.md", build_first_pass_prompt(self.output_dirs, config))
        write_text(prompts_dir / "round1_main_review_prompt.md", build_first_pass_main_prompt(self.output_dirs, config))
        write_text(
            prompts_dir / "round1_false_positive_prompt.md",
            build_first_pass_false_positive_prompt(self.output_dirs, config),
        )
        if getattr(self.provider, "hosted", False):
            imported = self._load_imported_outputs()
            if imported is not None:
                self.logger.info("Round1 imported external Codex/Claude Code outputs.")
                return imported
            self.logger.info("Round1 prompt pack generated for hosted agent execution.")
            return {
                "summary": "# First Review Report\n\nHosted-agent prompt generated. Run Codex or Claude Code with the Stage 2A/2B prompt pack and import the finalized outputs if desired.",
                "findings": [],
                "false_positive_review": [],
                "high_risk_targets": [],
            }
        result = self.provider.summarize_findings(findings, context)
        self.logger.info(f"Round1 AI generated {len(result.findings)} findings.")
        return {
            "summary": result.summary,
            "findings": [dataclass_to_dict(item) for item in result.findings],
            "false_positive_review": result.false_positive_reviews,
            "high_risk_targets": result.high_risk_targets,
        }

    def _load_imported_outputs(self) -> dict | None:
        input_dir = self.output_dirs["input"] / "ai" / "round1"
        findings_path = input_dir / "issue_list_round1.json"
        summary_path = input_dir / "detailed_review_round1.md"
        false_positive_review_path = input_dir / "false_positive_review.json"
        targets_path = input_dir / "high_risk_targets.json"
        if all(path.exists() for path in (findings_path, summary_path, false_positive_review_path, targets_path)):
            return {
                "summary": summary_path.read_text(encoding="utf-8"),
                "findings": load_json(findings_path),
                "false_positive_review": load_json(false_positive_review_path),
                "high_risk_targets": load_json(targets_path) if targets_path.exists() else [],
            }
        return None
