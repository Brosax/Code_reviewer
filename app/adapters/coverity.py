from __future__ import annotations

import json

from app.adapters.base import BaseToolAdapter
from app.models import RawArtifact


class CoverityAdapter(BaseToolAdapter):
    tool_name = "coverity"
    report_format = "json"

    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        payload = json.loads(raw_artifact.content)
        issues = payload.get("issues", payload if isinstance(payload, list) else [])
        findings: list[dict] = []
        for index, issue in enumerate(issues, start=1):
            event = issue.get("mainEvent", {})
            findings.append(
                {
                    "tool": self.tool_name,
                    "sequence": index,
                    "rule_id": issue.get("checkerName", "coverity-finding"),
                    "title": issue.get("type", issue.get("checkerName", "Coverity finding")),
                    "severity": issue.get("severity", "medium"),
                    "category": issue.get("subcategory", issue.get("type", "general")).lower(),
                    "file": event.get("filePathname", issue.get("filePathname", "")),
                    "line": int(event.get("lineNumber", issue.get("lineNumber", 1))),
                    "function": issue.get("functionDisplayName"),
                    "snippet": None,
                    "message": issue.get("displayImpact", issue.get("displayIssueType", "Coverity finding")),
                    "confidence": 0.84,
                    "raw_ref": f"{raw_artifact.copied_path}#issue-{index}",
                }
            )
        return findings

