from __future__ import annotations

from collections import defaultdict

from app.merge.dedup import are_duplicates
from app.models import SEVERITY_ORDER
from app.utils.fileops import write_json


class MergeEngine:
    def __init__(self, output_dirs, logger) -> None:
        self.output_dirs = output_dirs
        self.logger = logger

    def run(self, normalized: list[dict], round1: list[dict], source_recheck: list[dict], blind_review: list[dict]) -> dict:
        combined = normalized + round1 + source_recheck + blind_review
        groups: list[list[dict]] = []
        for finding in combined:
            placed = False
            for group in groups:
                if any(are_duplicates(finding, member) for member in group):
                    group.append(finding)
                    placed = True
                    break
            if not placed:
                groups.append([finding])

        merged_findings: list[dict] = []
        for index, group in enumerate(groups, start=1):
            merged_findings.append(self._merge_group(index, group))

        merged_findings.sort(key=lambda item: (-SEVERITY_ORDER[item["final_severity"]], item["file"], item["line"]))
        dedup_path = self.output_dirs["normalized"] / "findings_dedup.json"
        final_path = self.output_dirs["final"] / "final_findings.json"
        write_json(dedup_path, merged_findings)
        write_json(final_path, merged_findings)
        self.logger.info(f"Merged {len(combined)} findings into {len(merged_findings)} consolidated findings.")
        return {"findings": merged_findings}

    def _merge_group(self, index: int, group: list[dict]) -> dict:
        group_id = f"DEDUP-{index:04d}"
        final_severity = max((item.get("severity", "info") for item in group), key=lambda value: SEVERITY_ORDER.get(value, 0))
        avg_confidence = sum(float(item.get("confidence", 0.5)) for item in group) / len(group)
        source_count = len({label for item in group for label in _source_labels(item)})
        final_confidence = min(round(avg_confidence + min(0.05 * max(source_count - 1, 0), 0.2), 2), 0.99)
        file_value = group[0].get("file", "")
        line_value = min(int(item.get("line", 0)) for item in group)
        function_value = next((item.get("function") for item in group if item.get("function")), None)
        title = _pick_title(group)
        fix_suggestion = _pick_fix(group)
        validation_results = {item.get("validation_result") for item in group if item.get("validation_result")}
        if "partially_supported" in validation_results or any(item.get("suspected_false_positive") for item in group):
            status = "needs_manual_validation"
        elif "confirmed" in validation_results:
            status = "validated"
        else:
            status = "open"
        return {
            "id": group_id,
            "title": title,
            "category": group[0].get("category", "general"),
            "file": file_value,
            "line": line_value,
            "function": function_value,
            "final_severity": final_severity,
            "final_confidence": final_confidence,
            "fix_priority": _priority_for(final_severity, final_confidence),
            "status": status,
            "message": _pick_message(group),
            "snippet": next((item.get("snippet") for item in group if item.get("snippet")), None),
            "fix_suggestion": fix_suggestion,
            "sources": _unique_preserve_order(label for item in group for label in _source_labels(item)),
            "evidence": _unique_preserve_order(item.get("raw_ref", "") for item in group if item.get("raw_ref")),
            "dedup_group_id": group_id,
        }


def _pick_title(group: list[dict]) -> str:
    return sorted(group, key=lambda item: (-SEVERITY_ORDER.get(item.get("severity", "info"), 0), len(item.get("title", ""))))[0].get("title", "Finding")


def _pick_fix(group: list[dict]) -> str:
    for item in group:
        if item.get("fix_suggestion"):
            return item["fix_suggestion"]
    return "Review the affected code path and address the root cause before re-running analysis."


def _pick_message(group: list[dict]) -> str:
    return max(group, key=lambda item: len(item.get("message", ""))).get("message", "")


def _source_labels(item: dict) -> list[str]:
    review_trail = item.get("review_trail")
    if review_trail:
        return list(review_trail)
    stage = item.get("source_stage")
    if stage:
        if stage.startswith("blind_review"):
            return ["blind_review"]
        return [stage]
    return [item.get("tool", "unknown")]


def _priority_for(severity: str, confidence: float) -> str:
    if severity in {"critical", "high"} and confidence >= 0.7:
        return "P1"
    if severity in {"critical", "high", "medium"}:
        return "P2"
    return "P3"


def _unique_preserve_order(values) -> list[str]:
    seen = set()
    ordered: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return ordered
