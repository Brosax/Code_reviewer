from __future__ import annotations

from pathlib import Path

from app.ai.first_review import FirstReviewEngine
from app.ai.blind_review import BlindReviewEngine
from app.ai.providers import build_provider
from app.ai.source_recheck import SourceRecheckEngine
from app.collector import Collector
from app.config import ReviewConfig
from app.merge.consolidate import MergeEngine
from app.models import RunManifest, StageStatus, utc_now_iso
from app.reference_docs import reference_artifact_paths
from app.reports.markdown import ReportExporter
from app.utils.fileops import ensure_output_layout, load_json, write_json
from app.utils.logger import PipelineLogger


class ReviewOrchestrator:
    def __init__(self, config: ReviewConfig) -> None:
        self.config = config
        self.output_dirs = ensure_output_layout(config.output.dir)
        self.logger = PipelineLogger(self.output_dirs["logs"] / "pipeline.log")
        self.provider = build_provider(config.ai)
        self.manifest_path = self.output_dirs["root"] / "run_manifest.json"
        self.manifest = RunManifest(
            run_id=utc_now_iso().replace(":", "").replace("+00:00", "Z"),
            started_at=utc_now_iso(),
            config_snapshot={
                "project_root": str(config.project.root),
                "enabled_tools": list(config.enabled_tools().keys()),
                "provider": config.ai.provider,
                "model": config.ai.model,
            },
        )

    def run_all(self) -> None:
        self.run_collection()
        self.run_first_ai_review()
        self.run_source_recheck()
        self.run_blind_reviews()
        self.run_merge()
        self.run_export()

    def run_collection(self) -> None:
        collector = Collector(self.config, self.output_dirs, self.logger)
        findings, tool_runs = collector.collect()
        self.manifest.tool_runs = tool_runs
        merged_path = self.output_dirs["normalized"] / "findings_merged.json"
        reference_paths = reference_artifact_paths(self.output_dirs)
        write_json(merged_path, findings)
        self.manifest.artifacts["normalized_findings"] = str(merged_path)
        self.manifest.artifacts["initial_prompt_reference"] = str(reference_paths["initial_prompt"])
        self.manifest.artifacts["false_positive_reference"] = str(reference_paths["false_positive_prompt"])
        self.manifest.artifacts["sesip_reference_excerpt"] = str(reference_paths["sesip_test_plan_excerpt"])
        self.manifest.artifacts["reference_index"] = str(reference_paths["reference_index"])
        self._record_stage(
            "collect",
            "completed",
            [
                merged_path,
                reference_paths["initial_prompt"],
                reference_paths["false_positive_prompt"],
                reference_paths["sesip_test_plan_excerpt"],
                reference_paths["reference_index"],
            ],
            "Imported and normalized tool reports and prepared first-review reference inputs.",
        )

    def run_first_ai_review(self) -> None:
        findings = load_json(self.output_dirs["normalized"] / "findings_merged.json")
        engine = FirstReviewEngine(self.provider, self.output_dirs, self.logger)
        result = engine.run(findings, self.config)
        round1_dir = self.output_dirs["ai_round1"]
        issue_path = round1_dir / "issue_list_round1.json"
        report_path = round1_dir / "detailed_review_round1.md"
        false_positive_review_path = round1_dir / "false_positive_review.json"
        target_path = round1_dir / "high_risk_targets.json"
        write_json(issue_path, result["findings"])
        write_json(false_positive_review_path, result["false_positive_review"])
        write_json(target_path, result["high_risk_targets"])
        report_path.write_text(result["summary"], encoding="utf-8")
        self.manifest.artifacts["round1_findings"] = str(issue_path)
        self.manifest.artifacts["round1_report"] = str(report_path)
        self.manifest.artifacts["round1_false_positive_review"] = str(false_positive_review_path)
        self._record_stage(
            "first-pass",
            "completed",
            [issue_path, false_positive_review_path, report_path, target_path],
            "Generated first-pass AI report with false-positive validation.",
        )

    def run_source_recheck(self) -> None:
        findings = load_json(self.output_dirs["normalized"] / "findings_merged.json")
        round1_findings = load_json(self.output_dirs["ai_round1"] / "issue_list_round1.json")
        targets = load_json(self.output_dirs["ai_round1"] / "high_risk_targets.json")
        engine = SourceRecheckEngine(self.provider, self.output_dirs, self.logger)
        result = engine.run(findings, round1_findings, targets, self.config)
        recheck_dir = self.output_dirs["ai_source_recheck"]
        issue_path = recheck_dir / "issue_list_source_recheck.json"
        report_path = recheck_dir / "source_recheck_report.md"
        write_json(issue_path, result["findings"])
        report_path.write_text(result["summary"], encoding="utf-8")
        self.manifest.artifacts["source_recheck_findings"] = str(issue_path)
        self.manifest.artifacts["source_recheck_report"] = str(report_path)
        self._record_stage("source-pass", "completed", [issue_path, report_path], "Generated targeted source recheck report.")

    def run_blind_reviews(self) -> None:
        findings = load_json(self.output_dirs["normalized"] / "findings_merged.json")
        engine = BlindReviewEngine(self.provider, self.output_dirs, self.logger)
        result = engine.run(findings, self.config)
        blind_dir = self.output_dirs["ai_blind_review"]
        round1_path = blind_dir / "blind_review_round_1.md"
        round2_path = blind_dir / "blind_review_round_2.md"
        summary_path = blind_dir / "blind_review_summary.md"
        findings_path = blind_dir / "blind_review_findings.json"
        round1_path.write_text(result["round1_summary"], encoding="utf-8")
        round2_path.write_text(result["round2_summary"], encoding="utf-8")
        summary_path.write_text(result["summary"], encoding="utf-8")
        write_json(findings_path, result["findings"])
        self.manifest.artifacts["blind_review_findings"] = str(findings_path)
        self.manifest.artifacts["blind_review_summary"] = str(summary_path)
        self._record_stage(
            "blind-review",
            "completed",
            [round1_path, round2_path, summary_path, findings_path],
            "Generated multi-round blind review outputs.",
        )

    def run_merge(self) -> None:
        normalized = load_json(self.output_dirs["normalized"] / "findings_merged.json")
        round1 = load_json(self.output_dirs["ai_round1"] / "issue_list_round1.json")
        source_recheck = load_json(self.output_dirs["ai_source_recheck"] / "issue_list_source_recheck.json")
        blind_findings_path = self.output_dirs["ai_blind_review"] / "blind_review_findings.json"
        blind_review = load_json(blind_findings_path) if blind_findings_path.exists() else []
        merge_engine = MergeEngine(self.output_dirs, self.logger)
        result = merge_engine.run(normalized, round1, source_recheck, blind_review)
        self.manifest.artifacts["final_findings"] = str(self.output_dirs["final"] / "final_findings.json")
        self._record_stage("merge", "completed", [self.output_dirs["final"] / "final_findings.json"], "Merged findings into final JSON.")

    def run_export(self) -> None:
        final_findings = load_json(self.output_dirs["final"] / "final_findings.json")
        exporter = ReportExporter(self.output_dirs, self.logger)
        exporter.export(self.manifest, {"findings": final_findings})
        final_json = self.output_dirs["final"] / "final_findings.json"
        final_md = self.output_dirs["final"] / "final_code_review_report.md"
        final_html = self.output_dirs["final"] / "final_code_review.html"
        final_pdf = self.output_dirs["final"] / "final_code_review.pdf"
        summary_md = self.output_dirs["final"] / "executive_summary.md"
        self.manifest.artifacts["final_report_md"] = str(final_md)
        self.manifest.artifacts["final_report_html"] = str(final_html)
        self.manifest.artifacts["final_report_pdf"] = str(final_pdf)
        self._record_stage("export", "completed", [final_json, final_md, final_html, final_pdf, summary_md], "Exported final reports.")
        self.manifest.finished_at = utc_now_iso()
        write_json(self.manifest_path, self.manifest.to_dict())

    def _record_stage(self, name: str, status: str, output_files: list[Path], message: str) -> None:
        self.logger.info(f"[{name}] {message}")
        self.manifest.stage_status.append(
            StageStatus(
                name=name,
                status=status,
                message=message,
                output_files=[str(path) for path in output_files],
            )
        )
        write_json(self.manifest_path, self.manifest.to_dict())
