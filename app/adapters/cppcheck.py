from __future__ import annotations

import xml.etree.ElementTree as ET

from app.adapters.base import BaseToolAdapter
from app.models import RawArtifact


class CppcheckAdapter(BaseToolAdapter):
    tool_name = "cppcheck"
    report_format = "xml"

    def parse(self, raw_artifact: RawArtifact) -> list[dict]:
        root = ET.fromstring(raw_artifact.content)
        findings: list[dict] = []
        for index, error in enumerate(root.findall(".//error"), start=1):
            location = error.find("location")
            file_path = location.attrib.get("file", "") if location is not None else ""
            line = int(location.attrib.get("line", "1")) if location is not None else 1
            findings.append(
                {
                    "tool": self.tool_name,
                    "sequence": index,
                    "rule_id": error.attrib.get("id", "unknown"),
                    "title": error.attrib.get("msg", error.attrib.get("id", "Cppcheck finding")),
                    "severity": error.attrib.get("severity", "warning"),
                    "category": error.attrib.get("id", "general"),
                    "file": file_path,
                    "line": line,
                    "function": None,
                    "snippet": None,
                    "message": error.attrib.get("verbose", error.attrib.get("msg", "")),
                    "confidence": 0.78 if error.attrib.get("severity") == "error" else 0.62,
                    "raw_ref": f"{raw_artifact.copied_path}#error-{index}",
                }
            )
        return findings

