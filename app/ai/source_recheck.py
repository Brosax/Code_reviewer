from __future__ import annotations

from app.ai.prompt_builder import build_source_recheck_context, build_source_recheck_prompt
from app.models import dataclass_to_dict
from app.utils.chunker import extract_source_chunk
from app.utils.fileops import load_json, write_text


class SourceRecheckEngine:
    def __init__(self, provider, output_dirs, logger) -> None:
        self.provider = provider
        self.output_dirs = output_dirs
        self.logger = logger

    def run(self, findings: list[dict], round1_findings: list[dict], targets: list[dict], config) -> dict:
        context = build_source_recheck_context(config)
        prompt_path = self.output_dirs["ai_analysis"] / "prompts" / "source_recheck_prompt.md"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        write_text(prompt_path, build_source_recheck_prompt(self.output_dirs, config))
        if getattr(self.provider, "hosted", False):
            imported = self._load_imported_outputs()
            if imported is not None:
                self.logger.info("Source recheck imported external Codex/Claude Code outputs.")
                return imported
            self.logger.info("Source recheck prompt pack generated for hosted agent execution.")
            write_text(
                self.output_dirs["ai_source_recheck"] / "source_chunks_index.md",
                "# Source Chunks Index\n\nHosted-agent mode expects Codex/Claude Code to read source files directly from the workspace.",
            )
            return {
                "summary": "# Source Recheck Report\n\nHosted-agent prompt generated. Run Codex or Claude Code with the prompt pack and import results if desired.",
                "findings": [],
            }
        selected_targets = targets[:20]
        all_findings: list[dict] = []
        summaries: list[str] = ["# Source Recheck Report", ""]
        chunk_index_lines = ["# Source Chunks Index", ""]

        for target in selected_targets:
            chunk = extract_source_chunk(config.project.root, target["file"], int(target["line"]), config.ai.chunk_size)
            if chunk is None:
                self.logger.warning(f"Unable to create chunk for {target['file']}:{target['line']}.")
                continue
            chunk_index_lines.append(
                f"- {chunk.file}:{chunk.start_line}-{chunk.end_line} focus={chunk.focus_line} function={chunk.function or 'unknown'}"
            )
            relevant_prior = [
                item
                for item in round1_findings
                if item["file"] == target["file"] and abs(int(item["line"]) - int(target["line"])) <= 5
            ]
            result = self.provider.review_source_chunk(dataclass_to_dict(chunk), relevant_prior, context)
            if result.summary:
                summaries.append(result.summary)
                summaries.append("")
            all_findings.extend(dataclass_to_dict(item) for item in result.findings)

        write_text(self.output_dirs["ai_source_recheck"] / "source_chunks_index.md", "\n".join(chunk_index_lines))
        self.logger.info(f"Source recheck inspected {len(selected_targets)} targets and produced {len(all_findings)} findings.")
        return {
            "summary": "\n".join(summaries).strip(),
            "findings": all_findings,
        }

    def _load_imported_outputs(self) -> dict | None:
        input_dir = self.output_dirs["input"] / "ai" / "source-recheck"
        findings_path = input_dir / "issue_list_source_recheck.json"
        summary_path = input_dir / "source_recheck_report.md"
        if findings_path.exists() and summary_path.exists():
            return {
                "summary": summary_path.read_text(encoding="utf-8"),
                "findings": load_json(findings_path),
            }
        return None
