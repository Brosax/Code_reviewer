from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from app.ai.base import BaseAIProvider
from app.models import AIConfig, AiFinding, AiResponse, Round1Result, SourceReviewResult


UNSAFE_APIS = ("strcpy(", "strcat(", "sprintf(", "gets(", "vsprintf(")
TEST_ONLY_MARKERS = ("test", "tests", "fuzz", "example", "examples", "sample", "samples", "demo")


def build_provider(config: AIConfig) -> BaseAIProvider:
    provider = config.provider.lower()
    if provider == "heuristic":
        return HeuristicProvider(config.model)
    if provider in {"codex", "claude_code"}:
        return HostedAgentProvider(provider, config.model)
    if provider in {"openai", "anthropic"}:
        return UnsupportedRemoteProvider(provider, config.model)
    raise ValueError(f"Unsupported AI provider '{config.provider}'.")


class HostedAgentProvider(BaseAIProvider):
    hosted = True

    def __init__(self, provider_name: str, model: str) -> None:
        self.provider_name = provider_name
        self.model = model

    def generate(self, messages: list[dict], system_prompt: str, temperature: float, max_tokens: int) -> AiResponse:
        return AiResponse(content=f"Hosted provider '{self.provider_name}' requires Codex/Claude Code to execute the prompt pack.")

    def summarize_findings(self, findings: list[dict], project_context: dict) -> Round1Result:
        return Round1Result(summary="", findings=[], high_risk_targets=[], false_positive_reviews=[], provisional_findings=[])

    def review_source_chunk(self, chunk: dict, prior_findings: list[dict], project_context: dict) -> SourceReviewResult:
        return SourceReviewResult(summary="", findings=[])

    def blind_review_chunk(self, chunk: dict, perspective: str, project_context: dict) -> SourceReviewResult:
        return SourceReviewResult(summary="", findings=[])


class UnsupportedRemoteProvider(BaseAIProvider):
    def __init__(self, provider_name: str, model: str) -> None:
        self.provider_name = provider_name
        self.model = model

    def generate(self, messages: list[dict], system_prompt: str, temperature: float, max_tokens: int) -> AiResponse:
        raise NotImplementedError(f"Provider '{self.provider_name}' is not implemented in the offline MVP.")

    def summarize_findings(self, findings: list[dict], project_context: dict) -> Round1Result:
        raise NotImplementedError(f"Provider '{self.provider_name}' is not implemented in the offline MVP.")

    def review_source_chunk(self, chunk: dict, prior_findings: list[dict], project_context: dict) -> SourceReviewResult:
        raise NotImplementedError(f"Provider '{self.provider_name}' is not implemented in the offline MVP.")

    def blind_review_chunk(self, chunk: dict, perspective: str, project_context: dict) -> SourceReviewResult:
        raise NotImplementedError(f"Provider '{self.provider_name}' is not implemented in the offline MVP.")


class HeuristicProvider(BaseAIProvider):
    def __init__(self, model: str) -> None:
        self.model = model

    def generate(self, messages: list[dict], system_prompt: str, temperature: float, max_tokens: int) -> AiResponse:
        summary = f"Heuristic provider executed with {len(messages)} messages."
        return AiResponse(content=summary, metadata={"model": self.model, "temperature": temperature, "max_tokens": max_tokens})

    def summarize_findings(self, findings: list[dict], project_context: dict) -> Round1Result:
        grouped_by_file: dict[str, list[dict]] = defaultdict(list)
        severity_counts = Counter()
        project_root = Path(project_context["project_root"])
        ordered_findings = sorted(
            findings,
            key=lambda item: (
                item.get("tool") != "flawfinder",
                item.get("file", ""),
                int(item.get("line", 0)),
                item.get("id", ""),
            ),
        )

        for finding in ordered_findings:
            grouped_by_file[finding["file"]].append(finding)
            severity_counts[finding["severity"]] += 1

        provisional_findings = [
            _build_provisional_finding(index, finding, grouped_by_file[finding["file"]], project_root, project_context)
            for index, finding in enumerate(ordered_findings, start=1)
        ]
        false_positive_reviews = [_review_provisional_finding(finding, project_root) for finding in provisional_findings]

        review_by_vuln_id = {review["vuln_id"]: review for review in false_positive_reviews}
        validated_findings = [
            _apply_validation_result(finding, review_by_vuln_id[finding["vuln_id"]])
            for finding in provisional_findings
            if review_by_vuln_id[finding["vuln_id"]]["validation_result"] in {"confirmed", "partially_supported"}
        ]

        high_risk_targets = _select_high_risk_targets(validated_findings)
        summary = _format_round1_summary(
            project_context,
            severity_counts,
            grouped_by_file,
            provisional_findings,
            false_positive_reviews,
            validated_findings,
            high_risk_targets,
        )
        return Round1Result(
            summary=summary,
            findings=validated_findings,
            high_risk_targets=high_risk_targets,
            false_positive_reviews=false_positive_reviews,
            provisional_findings=provisional_findings,
        )

    def review_source_chunk(self, chunk: dict, prior_findings: list[dict], project_context: dict) -> SourceReviewResult:
        content = chunk["content"]
        file_path = chunk["file"]
        focus_line = chunk["focus_line"]
        existing_categories = {item["category"] for item in prior_findings}
        findings: list[AiFinding] = []

        pattern_definitions = [
            ("buffer", UNSAFE_APIS, "Unsafe C string API detected without guaranteed bounds checks.", "high"),
            ("memory", ("malloc(", "calloc(", "realloc("), "Allocated memory appears in the target area; verify all exit paths release ownership.", "medium"),
            ("concurrency", ("pthread_mutex_lock(", "std::mutex"), "Locking primitive found; verify unlock and exception safety on all paths.", "high"),
        ]

        for category, needles, message, severity in pattern_definitions:
            if category in existing_categories:
                continue
            if any(needle in content for needle in needles):
                line = _guess_line(content, needles[0], focus_line)
                findings.append(
                    AiFinding(
                        id=f"SRC-{len(findings) + 1:05d}",
                        tool="ai",
                        rule_id=f"source-{category}",
                        title=f"Potential {category} issue",
                        severity=severity,
                        category=category,
                        file=file_path,
                        line=line,
                        function=chunk.get("function"),
                        snippet=_extract_focus_snippet(content, line),
                        message=message,
                        confidence=0.61,
                        raw_ref=f"{file_path}:{line}",
                        source_stage="source_recheck",
                        reasoning_summary=f"Pattern-based source recheck flagged {category} risk in the selected chunk.",
                        fix_suggestion=_fix_for_category(category),
                        evidence_refs=[f"{file_path}:{line}"],
                        suspected_false_positive=False,
                    )
                )

        summary_lines = [
            "# Source Recheck Report",
            "",
            "## Recheck Scope",
            f"- Project: {project_context.get('project_root', '')}",
            f"- File: {file_path}",
            f"- Focus line: {focus_line}",
            "",
            "## Findings",
        ]
        if findings:
            for finding in findings:
                summary_lines.append(
                    f"- `{finding.severity}` {finding.title} at {finding.file}:{finding.line} - {finding.message}"
                )
        else:
            summary_lines.append("- No additional issues were identified in the selected chunk.")
        return SourceReviewResult(summary="\n".join(summary_lines), findings=findings)

    def blind_review_chunk(self, chunk: dict, perspective: str, project_context: dict) -> SourceReviewResult:
        content = chunk["content"]
        file_path = chunk["file"]
        findings: list[AiFinding] = []
        patterns = _blind_patterns(perspective)
        for category, title, needles, message, severity in patterns:
            if any(needle in content for needle in needles):
                line = _guess_first_line(content, needles)
                findings.append(
                    AiFinding(
                        id=f"BLIND-{perspective[:3].upper()}-{len(findings) + 1:05d}",
                        tool="ai",
                        rule_id=f"blind-{perspective}-{category}",
                        title=title,
                        severity=severity,
                        category=category,
                        file=file_path,
                        line=line,
                        function=chunk.get("function"),
                        snippet=_extract_focus_snippet(content, line),
                        message=message,
                        confidence=0.59 if perspective == "attacker" else 0.56,
                        raw_ref=f"{file_path}:{line}",
                        source_stage="blind_review",
                        reasoning_summary=f"{perspective} perspective identified a likely {category} weakness.",
                        fix_suggestion=_fix_for_category(category),
                        evidence_refs=[f"{file_path}:{line}"],
                        suspected_false_positive=False,
                    )
                )

        summary_lines = [
            f"# Blind Review Round - {perspective.title()}",
            "",
            f"- File: {file_path}",
            f"- Perspective: {perspective}",
            "",
            "## Findings",
        ]
        if findings:
            for finding in findings:
                summary_lines.append(f"- `{finding.severity}` {finding.title} at {finding.file}:{finding.line}")
        else:
            summary_lines.append("- No issues identified in this chunk for the selected perspective.")
        return SourceReviewResult(summary="\n".join(summary_lines), findings=findings)


def _build_provisional_finding(
    index: int,
    finding: dict,
    file_findings: list[dict],
    project_root: Path,
    project_context: dict,
) -> dict:
    file_path = finding["file"]
    line_number = int(finding["line"])
    source_line = _read_source_line(project_root, file_path, line_number)
    snippet = finding.get("snippet") or source_line
    severity = finding["severity"]
    suspected_false_positive = _is_likely_false_positive_seed(finding, file_path)
    confidence_value = _initial_confidence_value(finding, snippet, suspected_false_positive)
    confidence_rating = _confidence_rating(confidence_value)
    sesip_category, sesip_reason = _map_sesip_category(finding, file_path, snippet)
    sesip_scope = _map_sesip_scope(file_path, snippet, finding["message"])
    evidence = [
        {
            "file": file_path,
            "symbol": finding.get("function") or "Not visible",
            "line": line_number if line_number > 0 else "Not visible",
            "snippet": snippet or "Not visible",
            "source": finding.get("raw_ref", "Not visible"),
            "status": "visible" if source_line else "not_visible",
        }
    ]
    observed_facts = [
        f"{finding['tool']} reported `{finding['title']}` at {file_path}:{line_number}.",
        f"Visible snippet: {snippet}" if snippet else "Visible snippet: Not visible.",
        f"Normalized category: {finding['category']}.",
    ]
    inferences = [
        _build_reasoning_summary(finding, file_findings),
        f"SESIP mapping leans toward `{sesip_category}` because {sesip_reason}.",
    ]
    hypotheses = [
        "Validate reachability from untrusted input in source-pass.",
        "Confirm surrounding guards, object lifetime, and deployment context before treating impact as final.",
    ]
    description = (
        f"Static analysis flagged {finding['title']} in {file_path}:{line_number}. "
        f"The currently visible evidence suggests a `{finding['category']}` weakness, but surrounding control-flow context is limited."
    )
    impact = _impact_for_category(finding["category"])
    fix_suggestion = _build_fix_suggestion(finding)
    vuln_id = f"VULN-FR-{index:03d}"
    return {
        "id": vuln_id,
        "vuln_id": vuln_id,
        "tool": "ai",
        "rule_id": finding["rule_id"],
        "title": finding["title"],
        "name": finding["title"],
        "severity": severity,
        "category": finding["category"],
        "general_category": finding["category"],
        "sesip_category": sesip_category,
        "sesip_scope": sesip_scope,
        "sesip_reason": sesip_reason,
        "file": file_path,
        "line": line_number,
        "function": finding.get("function"),
        "snippet": snippet,
        "message": finding["message"],
        "description": description,
        "confidence": confidence_value,
        "confidence_rating": confidence_rating,
        "confidence_rationale": _confidence_rationale(confidence_rating, finding, snippet, suspected_false_positive),
        "raw_ref": finding["raw_ref"],
        "source_stage": "first_review",
        "source_tools": [finding["tool"]],
        "reasoning_summary": " ".join(inferences),
        "fix_suggestion": fix_suggestion,
        "fix_recommendation": fix_suggestion,
        "evidence_refs": [finding["raw_ref"]],
        "evidence": evidence,
        "observed_facts": observed_facts,
        "inferences": inferences,
        "hypotheses": hypotheses,
        "files_affected": [file_path],
        "lines_or_command_snippets": [f"{file_path}:{line_number}"],
        "attack_scenario": _attack_scenario_for_category(finding["category"], file_path),
        "impact": impact,
        "preconditions": "Attacker can reach the flagged code path through repository-visible inputs or integration paths. Exact reachability is not yet proven.",
        "reproduce_steps": "Review the flagged call site, trace caller-controlled data into it, and rerun the relevant static analysis with the full build configuration.",
        "suggested_patch_direction": _patch_direction_for_category(finding["category"]),
        "verification_steps": [
            f"Inspect {file_path}:{line_number} together with adjacent bounds/null/lifetime checks.",
            "Confirm whether the flagged path is reachable in production code.",
            "Re-run static analysis after remediation and add a focused regression test if applicable.",
        ],
        "cwe_mapping": _cwe_for_category(finding["category"]),
        "rough_cvss_vector": "Not visible",
        "existing_mitigations_observed": ["Not visible"],
        "related_code_paths": ["Not visible"],
        "related_previous_vulnerability": {"reference": "Not visible", "relationship": "unclear"},
        "suspected_false_positive": suspected_false_positive,
        "validation_result": "pending",
        "review_trail": ["first_review"],
        "reference_files": project_context.get("reference_files", {}),
    }


def _review_provisional_finding(finding: dict, project_root: Path) -> dict:
    source_path = project_root / finding["file"]
    evidence_validated = []
    failed_assumptions: list[str] = []
    revised_confidence = finding["confidence_rating"]
    revised_severity = finding["severity"]
    validation_result = "partially_supported"
    reasoning = ""
    recommended_action = "downgrade_confidence"

    if not source_path.exists():
        validation_result = "hallucination"
        revised_confidence = "unclear"
        revised_severity = "not_visible"
        failed_assumptions.append("Referenced file is not visible in the provided repository.")
        reasoning = "The finding references a file path that is not present in the visible repository, so the claim cannot be validated."
        recommended_action = "reject_finding"
        evidence_validated.append({"file": finding["file"], "symbol": finding.get("function") or "Not visible", "status": "missing"})
        return _build_validation_record(
            finding,
            validation_result,
            revised_confidence,
            revised_severity,
            evidence_validated,
            failed_assumptions,
            reasoning,
            recommended_action,
        )

    line_status, visible_line = _validate_line(source_path, int(finding["line"]))
    evidence_validated.append(
        {
            "file": finding["file"],
            "symbol": finding.get("function") or "Not visible",
            "line": finding["line"],
            "status": line_status,
            "snippet": visible_line or "Not visible",
        }
    )
    if line_status != "exists":
        validation_result = "hallucination"
        revised_confidence = "unclear"
        revised_severity = "not_visible"
        failed_assumptions.append("Referenced line is not visible in the provided repository.")
        reasoning = "The file exists, but the referenced line could not be validated, so the claim cannot withstand evidence review."
        recommended_action = "reject_finding"
        return _build_validation_record(
            finding,
            validation_result,
            revised_confidence,
            revised_severity,
            evidence_validated,
            failed_assumptions,
            reasoning,
            recommended_action,
        )

    normalized_line = visible_line.lower()
    path_lower = finding["file"].lower()
    if any(marker in path_lower for marker in TEST_ONLY_MARKERS):
        validation_result = "false_positive"
        revised_confidence = "unclear"
        revised_severity = "informational"
        failed_assumptions.append("The flagged code appears to live in test/example/fuzz-only scope.")
        reasoning = "The visible code path is not obviously production-reachable, so the original impact claim is overstated."
        recommended_action = "reject_finding"
        return _build_validation_record(
            finding,
            validation_result,
            revised_confidence,
            revised_severity,
            evidence_validated,
            failed_assumptions,
            reasoning,
            recommended_action,
        )

    if finding["suspected_false_positive"] and not any(api in normalized_line for api in UNSAFE_APIS):
        validation_result = "false_positive"
        revised_confidence = "unclear"
        revised_severity = "informational"
        failed_assumptions.append("Tool-only signal is not backed by a clearly dangerous construct on the visible line.")
        reasoning = "The finding looks driven by style/info or incomplete build context rather than a repository-visible vulnerability."
        recommended_action = "reject_finding"
        return _build_validation_record(
            finding,
            validation_result,
            revised_confidence,
            revised_severity,
            evidence_validated,
            failed_assumptions,
            reasoning,
            recommended_action,
        )

    if finding["category"] == "buffer" and any(api in normalized_line for api in UNSAFE_APIS):
        validation_result = "confirmed"
        revised_confidence = "likely"
        revised_severity = finding["severity"] if finding["severity"] in {"high", "critical"} else "high"
        reasoning = "The visible line contains an unsafe string API consistent with the reported buffer-risk pattern."
        recommended_action = "keep_as_is"
    elif finding["category"] == "null-deref" and ("->" in normalized_line or "*" in normalized_line):
        validation_result = "partially_supported"
        revised_confidence = "possible"
        revised_severity = finding["severity"] if finding["severity"] != "critical" else "high"
        failed_assumptions.append("A full null-check and reachability proof is not visible from the single-line evidence.")
        reasoning = "A dereference-like construct is visible, but the surrounding guard conditions are not fully validated."
        recommended_action = "downgrade_confidence"
    elif finding["category"] == "memory" and any(token in normalized_line for token in ("malloc(", "calloc(", "realloc(", "free(")):
        validation_result = "partially_supported"
        revised_confidence = "possible"
        revised_severity = finding["severity"] if finding["severity"] not in {"critical"} else "high"
        failed_assumptions.append("Resource lifetime cannot be proven from the local evidence alone.")
        reasoning = "Memory-management primitives are visible, but ownership and cleanup behavior require wider control-flow review."
        recommended_action = "downgrade_confidence"
    else:
        validation_result = "partially_supported"
        revised_confidence = "possible"
        revised_severity = finding["severity"] if finding["severity"] != "critical" else "high"
        failed_assumptions.append("End-to-end reachability and exploit impact are not fully proven by the available evidence.")
        reasoning = "The file and line exist, but the available evidence does not fully prove the original confidence or impact claim."
        recommended_action = "downgrade_confidence"

    return _build_validation_record(
        finding,
        validation_result,
        revised_confidence,
        revised_severity,
        evidence_validated,
        failed_assumptions,
        reasoning,
        recommended_action,
    )


def _apply_validation_result(finding: dict, review: dict) -> dict:
    retained = dict(finding)
    retained["validation_result"] = review["validation_result"]
    retained["review_trail"] = ["first_review", "false_positive_review"]
    retained["confidence_rating"] = review["revised_confidence"]
    retained["confidence"] = _confidence_numeric(review["revised_confidence"], retained["confidence"])
    retained["confidence_rationale"] = review["reasoning"]
    retained["severity"] = _normalize_reviewed_severity(review["revised_severity"], retained["severity"])
    retained["message"] = f"{retained['message']} Validation: {review['reasoning']}"
    retained["fix_priority_hint"] = "validated" if review["validation_result"] == "confirmed" else "needs_source_recheck"
    return retained


def _build_validation_record(
    finding: dict,
    validation_result: str,
    revised_confidence: str,
    revised_severity: str,
    evidence_validated: list[dict],
    failed_assumptions: list[str],
    reasoning: str,
    recommended_action: str,
) -> dict:
    return {
        "vuln_id": finding["vuln_id"],
        "validation_result": validation_result,
        "original_confidence": finding["confidence_rating"],
        "original_severity": finding["severity"],
        "revised_confidence": revised_confidence,
        "revised_severity": revised_severity,
        "evidence_validated": evidence_validated,
        "failed_assumptions": failed_assumptions,
        "reasoning": reasoning,
        "recommended_action": recommended_action,
        "source_stage": "false_positive_review",
    }


def _build_fix_suggestion(finding: dict) -> str:
    category = finding["category"].lower()
    if "buffer" in category or "overflow" in category:
        return "Replace unsafe string handling with bounded APIs and validate destination sizes."
    if "memory" in category or "leak" in category:
        return "Ensure ownership is explicit and release resources on every error path."
    if "concurrency" in category or "lock" in category or "mutex" in finding["message"].lower():
        return "Ensure every lock acquisition has a matching unlock on all control-flow paths or use RAII wrappers."
    if "null" in finding["message"].lower():
        return "Add null checks before dereference and align caller contracts."
    return "Review the flagged code path, add explicit guards, and document the intended invariant."


def _build_reasoning_summary(finding: dict, file_findings: list[dict]) -> str:
    corroboration = sum(1 for item in file_findings if item["category"] == finding["category"])
    if corroboration > 1:
        return f"Similar {finding['category']} findings recur in the same file, which raises confidence in a shared root cause."
    return "The issue is locally scoped in the current file and should be reviewed with adjacent error-handling branches."


def _select_high_risk_targets(findings: list[dict]) -> list[dict]:
    candidates: dict[tuple[str, int, str], dict] = {}
    repeated: Counter[tuple[str, int, str]] = Counter((item["file"], item["line"], item["category"]) for item in findings)
    for finding in findings:
        key = (finding["file"], finding["line"], finding["category"])
        if key in candidates:
            continue
        if finding["severity"] in {"high", "critical"} or finding["validation_result"] == "confirmed" or repeated[key] > 1:
            candidates[key] = {
                "file": finding["file"],
                "line": finding["line"],
                "function": finding.get("function"),
                "category": finding["category"],
                "sesip_category": finding.get("sesip_category", "MISC"),
                "sesip_scope": finding.get("sesip_scope", "unclear"),
                "reason": _target_reason(finding, repeated[key]),
            }
    ordered = sorted(candidates.values(), key=lambda item: (item["file"], item["line"], item["category"]))
    return ordered[:20]


def _format_round1_summary(
    project_context: dict,
    severity_counts: Counter,
    grouped_by_file: dict[str, list[dict]],
    provisional_findings: list[dict],
    false_positive_reviews: list[dict],
    validated_findings: list[dict],
    high_risk_targets: list[dict],
) -> str:
    review_counts = Counter(item["validation_result"] for item in false_positive_reviews)
    rejected = [item for item in false_positive_reviews if item["validation_result"] in {"false_positive", "hallucination"}]
    lines = [
        "# First Review Report",
        "",
        "## Overview",
        f"- Project root: {project_context.get('project_root', '')}",
        f"- Enabled tools: {', '.join(project_context.get('enabled_tools', []))}",
        f"- Flawfinder-first mode: {'yes' if project_context.get('flawfinder_first') else 'no'}",
        f"- Provisional findings: {len(provisional_findings)}",
        f"- Validated findings retained: {len(validated_findings)}",
        "",
        "## Inputs and Evidence Used",
        f"- Normalized findings: {project_context.get('normalized_findings_path', 'Not visible')}",
        f"- Logs directory: {project_context.get('logs_dir', 'Not visible')}",
        f"- Reference bundle: {project_context.get('reference_files', {})}",
        f"- Severity mix from imported findings: critical={severity_counts.get('critical', 0)}, high={severity_counts.get('high', 0)}, medium={severity_counts.get('medium', 0)}, low={severity_counts.get('low', 0)}, info={severity_counts.get('info', 0)}",
        "",
        "## Observed Facts",
    ]
    for finding in provisional_findings[:8]:
        lines.append(f"- {finding['vuln_id']}: {finding['observed_facts'][0]}")
    if not provisional_findings:
        lines.append("- No provisional findings were generated.")

    lines.extend(["", "## Inferences"])
    hottest_files = sorted(grouped_by_file.items(), key=lambda item: len(item[1]), reverse=True)[:5]
    for file_path, file_findings in hottest_files:
        lines.append(f"- {file_path}: {len(file_findings)} imported findings suggest concentrated review effort.")
    sesip_counts = Counter(item.get("sesip_category", "MISC") for item in provisional_findings)
    if sesip_counts:
        lines.append(f"- SESIP mapping coverage: {dict(sorted(sesip_counts.items()))}")
    else:
        lines.append("- SESIP mapping coverage: none")

    lines.extend(["", "## Provisional Findings"])
    for finding in provisional_findings[:12]:
        lines.append(
            f"- {finding['vuln_id']} `{finding['severity']}`/{finding['confidence_rating']} {finding['title']} at {finding['file']}:{finding['line']} [{finding['sesip_category']}/{finding['sesip_scope']}]"
        )
    if not provisional_findings:
        lines.append("- No provisional findings were generated.")

    lines.extend(["", "## False-Positive Review Results"])
    lines.append(f"- Confirmed: {review_counts.get('confirmed', 0)}")
    lines.append(f"- Partially supported: {review_counts.get('partially_supported', 0)}")
    lines.append(f"- False positives: {review_counts.get('false_positive', 0)}")
    lines.append(f"- Hallucinations: {review_counts.get('hallucination', 0)}")
    if rejected:
        lines.append("- Rejected findings:")
        for review in rejected[:10]:
            lines.append(f"  - {review['vuln_id']}: {review['validation_result']} because {review['reasoning']}")
    else:
        lines.append("- No provisional findings were rejected.")

    lines.extend(["", "## Validated Findings"])
    if validated_findings:
        for finding in validated_findings:
            lines.append(
                f"- {finding['vuln_id']} `{finding['severity']}`/{finding['validation_result']} {finding['title']} at {finding['file']}:{finding['line']} [{finding['sesip_category']}/{finding['sesip_scope']}]"
            )
    else:
        lines.append("- No findings survived false-positive review.")

    lines.extend(["", "## High-Risk Targets for Source Recheck"])
    if high_risk_targets:
        for target in high_risk_targets:
            lines.append(
                f"- {target['file']}:{target['line']} [{target['category']} | {target['sesip_category']}/{target['sesip_scope']}] because {target['reason']}"
            )
    else:
        lines.append("- No retained findings were strong enough to seed source recheck.")
    return "\n".join(lines)


def _initial_confidence_value(finding: dict, snippet: str | None, suspected_false_positive: bool) -> float:
    value = float(finding.get("confidence", 0.5))
    if snippet:
        value += 0.08
    if finding["severity"] in {"high", "critical"}:
        value += 0.05
    if suspected_false_positive:
        value -= 0.22
    return round(min(max(value, 0.2), 0.95), 2)


def _is_likely_false_positive_seed(finding: dict, file_path: str) -> bool:
    message = finding["message"].lower()
    title = finding["title"].lower()
    category = finding["category"].lower()
    return (
        finding["severity"] == "info"
        or "style" in category
        or "missinginclude" in title
        or "missinginclude" in message
        or "inconclusive" in message
        or any(marker in file_path.lower() for marker in TEST_ONLY_MARKERS)
    )


def _confidence_rating(value: float) -> str:
    if value >= 0.75:
        return "likely"
    if value >= 0.5:
        return "possible"
    return "unclear"


def _confidence_numeric(rating: str, original: float) -> float:
    if rating == "likely":
        return max(original, 0.8)
    if rating == "possible":
        return min(max(original, 0.58), 0.7)
    return min(original, 0.45)


def _confidence_rationale(rating: str, finding: dict, snippet: str | None, suspected_false_positive: bool) -> str:
    if rating == "likely":
        return "Repository-visible code and the static-analysis signal are aligned closely enough to treat the issue as likely."
    if suspected_false_positive:
        return "The signal looks affected by incomplete build context, style-only indicators, or non-production scope, so confidence remains unclear."
    if snippet:
        return "There is some repository-visible evidence, but wider reachability and execution context still need confirmation."
    return "The current evidence is too limited to move beyond an unclear assessment."


def _map_sesip_category(finding: dict, file_path: str, snippet: str | None) -> tuple[str, str]:
    source = " ".join(filter(None, [finding["category"], finding["title"], finding["message"], file_path, snippet or ""])).lower()
    if any(token in source for token in ("boot", "bootrom", "firmware", "sb3", "otp", "rollback")):
        return "FW", "the visible evidence relates to boot, firmware, or secure-update handling"
    if any(token in source for token in ("wifi", "bluetooth", "uart", "pcie", "spi", "i2c", "tls", "socket", "packet", "network", "communication")):
        return "COM", "the visible evidence touches communication channels or protocol handling"
    if any(token in source for token in ("aes", "sha", "ecdsa", "key", "crypto", "cipher", "hash")):
        return "CRY", "the visible evidence references cryptographic material or verification logic"
    if any(token in source for token in ("jtag", "debug", "interface", "api")):
        return "INT", "the visible evidence references external or debug interfaces"
    if any(token in source for token in ("lifecycle", "life cycle", "secure boot", "auth", "permission", "privilege", "uuid")):
        return "LOG", "the visible evidence maps to security state, authorization, or logical trust boundaries"
    if any(token in source for token in ("glitch", "fault injection", "voltage", "clock")):
        return "POW", "the visible evidence touches glitch or fault-injection resistance"
    if any(token in source for token in ("side channel", "timing", "cache", "power leakage")):
        return "SCA", "the visible evidence touches side-channel style concerns"
    if any(token in source for token in ("physical", "tamper", "chip")):
        return "PHY", "the visible evidence references direct physical interaction"
    if finding["category"] in {"buffer", "memory", "null-deref"}:
        return "MEM", "the visible evidence is centered on memory handling and corruption risk"
    if any(token in source for token in ("overflow", "pointer", "memory", "free", "malloc", "null")):
        return "MEM", "the visible evidence is centered on memory handling and corruption risk"
    if any(token in source for token in ("logic", "state", "check", "validation")):
        return "SW", "the visible evidence looks like a software implementation issue"
    return "MISC", "the current evidence does not map cleanly to a narrower SESIP class"


def _map_sesip_scope(file_path: str, snippet: str | None, message: str) -> str:
    source = " ".join(filter(None, [file_path, snippet or "", message])).lower()
    if any(token in source for token in ("boot", "bootrom", "seboot", "otp", "sb3", "init")):
        return "secure_initialization"
    if any(token in source for token in ("update", "rollback", "image", "manifest", "certificate")):
        return "firmware_update"
    if any(token in source for token in ("wifi", "bluetooth", "nanotls", "tls", "network", "packet", "socket", "communication")):
        return "secure_communication"
    if any(token in source for token in ("debug", "jtag", "lifecycle", "life cycle", "uuid")):
        return "life_cycle_debug"
    return "unclear"


def _impact_for_category(category: str) -> str:
    if category == "buffer":
        return "Potential integrity and availability impact from memory corruption, with possible confidentiality exposure depending on surrounding layout."
    if category == "memory":
        return "Potential availability degradation or resource exhaustion, with integrity impact if ownership handling is unsafe."
    if category == "null-deref":
        return "Likely availability impact from process crash or faulted control flow."
    if category == "concurrency":
        return "Potential integrity and availability impact from races, stale state, or deadlock."
    return "Impact is plausible but not fully visible from the currently available evidence."


def _attack_scenario_for_category(category: str, file_path: str) -> str:
    if category == "buffer":
        return f"An attacker reaches {file_path} with oversized or malformed input and triggers an unsafe copy/formatting path."
    if category == "memory":
        return f"An attacker drives repeated or exceptional paths in {file_path} until ownership or cleanup failures become observable."
    if category == "null-deref":
        return f"An attacker causes a null or invalid reference to flow into the code path in {file_path}, causing a crash or fault."
    if category == "concurrency":
        return f"An attacker or competing workload triggers interleaving in {file_path} that exposes race or deadlock behavior."
    return f"An attacker reaches the flagged path in {file_path}; the exact exploit chain is not yet fully visible."


def _patch_direction_for_category(category: str) -> str:
    if category == "buffer":
        return "Replace unsafe APIs, carry explicit lengths through the call chain, and enforce destination-size checks before copy or format operations."
    if category == "memory":
        return "Clarify ownership, centralize cleanup, and add structured error exits so resource release is balanced."
    if category == "null-deref":
        return "Move validation ahead of dereference and document nullability contracts at the API boundary."
    if category == "concurrency":
        return "Use single-owner locking or scoped guards and re-check invariants on every state transition."
    return "Constrain the input/state transition explicitly and document the invariant in code."


def _cwe_for_category(category: str) -> str:
    return {
        "buffer": "CWE-120/CWE-787",
        "memory": "CWE-401/CWE-415",
        "null-deref": "CWE-476",
        "concurrency": "CWE-362",
    }.get(category, "Not visible")


def _normalize_reviewed_severity(reviewed: str, original: str) -> str:
    if reviewed in {"critical", "high", "medium", "low", "info"}:
        return reviewed
    if reviewed == "informational":
        return "info"
    return original


def _target_reason(finding: dict, repetition_count: int) -> str:
    if finding["validation_result"] == "confirmed":
        return "confirmed by false-positive review and suitable for targeted source recheck"
    if finding["severity"] in {"high", "critical"}:
        return "retained after false-positive review with high residual severity"
    if repetition_count > 1:
        return "multiple retained signals point to the same location"
    return "partially supported finding still needs source confirmation"


def _read_source_line(project_root: Path, file_path: str, line_number: int) -> str | None:
    source_path = project_root / file_path
    if not source_path.exists() or line_number <= 0:
        return None
    try:
        lines = source_path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        lines = source_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if line_number > len(lines):
        return None
    return lines[line_number - 1].strip()


def _validate_line(source_path: Path, line_number: int) -> tuple[str, str | None]:
    if line_number <= 0:
        return "missing", None
    try:
        lines = source_path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        lines = source_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if line_number > len(lines):
        return "missing", None
    return "exists", lines[line_number - 1].strip()


def _guess_line(content: str, needle: str, fallback: int) -> int:
    for line in content.splitlines():
        if needle in line:
            prefix = line.split(":", 1)[0]
            if prefix.isdigit():
                return int(prefix)
    return fallback


def _extract_focus_snippet(content: str, line_number: int) -> str | None:
    for line in content.splitlines():
        prefix, _, snippet = line.partition(":")
        if prefix.isdigit() and int(prefix) == line_number:
            return snippet.strip()
    return None


def _fix_for_category(category: str) -> str:
    if category == "buffer":
        return "Replace unsafe string manipulation with bounded alternatives and centralize length validation."
    if category == "memory":
        return "Document ownership and release resources on both success and failure paths."
    if category == "concurrency":
        return "Pair every lock with a guaranteed unlock path and prefer RAII when possible."
    if category == "null-deref":
        return "Validate pointers before use and order checks before any dereference or copy operation."
    return "Review the implementation invariant and add explicit checks."


def _blind_patterns(perspective: str) -> list[tuple[str, str, tuple[str, ...], str, str]]:
    if perspective == "attacker":
        return [
            ("buffer", "Unsafe string handling reachable from input", UNSAFE_APIS, "Unsafe string APIs may allow attacker-controlled overflow or truncation bugs.", "high"),
            ("null-deref", "Unchecked input use before validation", ("strcpy(", "sprintf(", "memcpy("), "Potentially attacker-controlled input is used before a visible null or bounds check.", "high"),
            ("injection", "Command execution sink detected", ("system(", "popen(", "exec"), "External command execution should be treated as injection-sensitive and manually reviewed.", "high"),
        ]
    return [
        ("memory", "Resource lifetime is not obviously balanced", ("malloc(", "calloc(", "realloc(", "new "), "Allocated memory or ownership transfer needs explicit cleanup on all exits.", "medium"),
        ("concurrency", "Locking path lacks visible release", ("pthread_mutex_lock(", "lock_guard", "std::mutex"), "Synchronization appears in the chunk; verify unlock, scope exit, and exceptional control flow.", "high"),
        ("error-handling", "Early return may bypass cleanup", ("return -1", "return false", "goto fail"), "Error-handling paths should preserve cleanup and state restoration invariants.", "medium"),
    ]


def _guess_first_line(content: str, needles: tuple[str, ...]) -> int:
    for line in content.splitlines():
        prefix, _, snippet = line.partition(":")
        if prefix.isdigit() and any(needle in snippet for needle in needles):
            return int(prefix)
    return 1
