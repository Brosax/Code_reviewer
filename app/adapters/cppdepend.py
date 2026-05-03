from __future__ import annotations

import xml.etree.ElementTree as ET

from app.adapters.base import BaseToolAdapter
from app.models import RawArtifact


class CppDependAdapter(BaseToolAdapter):
    tool_name = "cppdepend"
    report_format = "xml"

    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        root = ET.fromstring(raw_artifact.content)
        findings: list[dict] = []
        for index, violation in enumerate(root.findall(".//Violation"), start=1):
            file_node = violation.find(".//File")
            description = violation.findtext("Description", default="CppDepend violation")
            element = violation.find(".//Element")
            findings.append(
                {
                    "tool": self.tool_name,
                    "sequence": index,
                    "rule_id": violation.attrib.get("RuleId", "unknown"),
                    "title": violation.attrib.get("RuleId", "CppDepend violation"),
                    "severity": violation.attrib.get("Severity", "Medium"),
                    "category": "design",
                    "file": file_node.attrib.get("Path", "") if file_node is not None else "",
                    "line": int(file_node.attrib.get("Line", "1")) if file_node is not None else 1,
                    "function": element.attrib.get("FullName") if element is not None else None,
                    "snippet": None,
                    "message": description.strip(),
                    "confidence": 0.67,
                    "raw_ref": f"{raw_artifact.copied_path}#violation-{index}",
                }
            )
        return findings

