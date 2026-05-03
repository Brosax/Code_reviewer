from __future__ import annotations

from collections import Counter

from app.ai.prompt_builder import build_blind_review_prompt
from app.models import dataclass_to_dict
from app.utils.chunker import extract_source_chunk
from app.utils.fileops import load_json, write_text


class BlindReviewEngine:
    def __init__(self, provider, output_dirs, logger) -> None:
        self.provider = provider
        self.output_dirs = output_dirs
        self.logger = logger

    def run(self, findings: list[dict], config) -> dict:
        prompts_dir = self.output_dirs["ai_analysis"] / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        write_text(prompts_dir / "blind_review_prompt_1.md", build_blind_review_prompt(self.output_dirs, config, "attacker"))
        write_text(prompts_dir / "blind_review_prompt_2.md", build_blind_review_prompt(self.output_dirs, config, "standards"))
        if getattr(self.provider, "hosted", False):
            imported = self._load_imported_outputs()
            if imported is not None:
                self.logger.info("Blind review imported external Codex/Claude Code outputs.")
                return imported
            self.logger.info("Blind review prompt packs generated for hosted agent execution.")
            return {
                "round1_summary": "# Blind Review Round 1\n\nHosted-agent prompt generated for attacker perspective.",
                "round2_summary": "# Blind Review Round 2\n\nHosted-agent prompt generated for standards perspective.",
                "summary": "# Blind Review Summary\n\nHosted-agent prompts generated. Run Codex or Claude Code with the prompt pack and import results if desired.",
                "findings": [],
            }
        candidate_files = self._select_files(findings)
        round1_findings: list[dict] = []
        round2_findings: list[dict] = []
        round1_sections = ["# Blind Review Round 1", "", "## Perspective", "- Attacker"]
        round2_sections = ["# Blind Review Round 2", "", "## Perspective", "- Security standard / code quality"]

        for file_path in candidate_files:
            line_hint = self._line_hint(findings, file_path)
            chunk = extract_source_chunk(config.project.root, file_path, line_hint, config.ai.chunk_size)
            if chunk is None:
                continue
            attacker_result = self.provider.blind_review_chunk(dataclass_to_dict(chunk), "attacker", {"project_root": str(config.project.root)})
            standards_result = self.provider.blind_review_chunk(dataclass_to_dict(chunk), "standards", {"project_root": str(config.project.root)})
            round1_findings.extend(dataclass_to_dict(item) for item in attacker_result.findings)
            round2_findings.extend(dataclass_to_dict(item) for item in standards_result.findings)
            round1_sections.extend(["", attacker_result.summary])
            round2_sections.extend(["", standards_result.summary])

        all_findings = round1_findings + round2_findings
        summary = self._build_summary(round1_findings, round2_findings)
        self.logger.info(f"Blind review generated {len(all_findings)} findings across two rounds.")
        return {
            "round1_summary": "\n".join(round1_sections).strip(),
            "round2_summary": "\n".join(round2_sections).strip(),
            "summary": summary,
            "findings": all_findings,
        }

    def _load_imported_outputs(self) -> dict | None:
        input_dir = self.output_dirs["input"] / "ai" / "blind-review"
        findings_path = input_dir / "blind_review_findings.json"
        round1_path = input_dir / "blind_review_round_1.md"
        round2_path = input_dir / "blind_review_round_2.md"
        summary_path = input_dir / "blind_review_summary.md"
        if all(path.exists() for path in (findings_path, round1_path, round2_path, summary_path)):
            return {
                "round1_summary": round1_path.read_text(encoding="utf-8"),
                "round2_summary": round2_path.read_text(encoding="utf-8"),
                "summary": summary_path.read_text(encoding="utf-8"),
                "findings": load_json(findings_path),
            }
        return None

    def _select_files(self, findings: list[dict]) -> list[str]:
        counts = Counter(item["file"] for item in findings)
        ordered = [file_path for file_path, _count in counts.most_common(5)]
        return ordered

    def _line_hint(self, findings: list[dict], file_path: str) -> int:
        file_lines = [int(item["line"]) for item in findings if item["file"] == file_path]
        return min(file_lines) if file_lines else 1

    def _build_summary(self, round1_findings: list[dict], round2_findings: list[dict]) -> str:
        round1_keys = {(item["file"], item["line"], item["category"]) for item in round1_findings}
        round2_keys = {(item["file"], item["line"], item["category"]) for item in round2_findings}
        overlap = sorted(round1_keys & round2_keys)
        summary_lines = [
            "# Blind Review Summary",
            "",
            "## Review Strategy",
            "- Round 1: attacker perspective",
            "- Round 2: security standard / code quality perspective",
            "",
            "## Issues Not Found in Tool Scan",
        ]
        unique_round1 = [item for item in round1_findings if (item["file"], item["line"], item["category"]) not in round2_keys]
        unique_round2 = [item for item in round2_findings if (item["file"], item["line"], item["category"]) not in round1_keys]
        if unique_round1 or unique_round2:
            for item in unique_round1[:10] + unique_round2[:10]:
                summary_lines.append(f"- {item['file']}:{item['line']} [{item['category']}] {item['title']}")
        else:
            summary_lines.append("- No blind-review-only findings were identified.")
        summary_lines.extend(["", "## Repeatedly Confirmed Findings"])
        if overlap:
            for file_path, line, category in overlap:
                summary_lines.append(f"- {file_path}:{line} [{category}]")
        else:
            summary_lines.append("- No issues were confirmed by both blind review rounds.")
        return "\n".join(summary_lines)
