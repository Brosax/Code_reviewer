from __future__ import annotations

import shutil
import tempfile
import unittest
import json
import subprocess
import sys
from pathlib import Path

from app.collector import Collector
from app.config import ConfigError, load_config
from app.main import main
from app.merge.dedup import are_duplicates
from app.utils.fileops import ensure_output_layout, load_json
from app.utils.logger import PipelineLogger


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.workdir = Path(self.temp_dir.name)
        shutil.copytree(EXAMPLES / "sample_project", self.workdir / "sample_project")
        shutil.copytree(EXAMPLES / "reports", self.workdir / "reports")
        shutil.copytree(ROOT / "sesip source", self.workdir / "sesip source")
        shutil.copy2(EXAMPLES / "project_info.md", self.workdir / "project_info.md")
        self.config_path = self.workdir / "review_config.yaml"
        self._write_config("heuristic")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _write_config(self, provider: str) -> None:
        self.config_path.write_text(
            "\n".join(
                [
                    "project:",
                    "  root: ./sample_project",
                    "  language: c_cpp",
                    "  project_info: ./project_info.md",
                    "",
                    "tools:",
                    "  cppcheck:",
                    "    enabled: true",
                    "    mode: import",
                    "    report_path: ./reports/cppcheck.xml",
                    "  flawfinder:",
                    "    enabled: true",
                    "    mode: import",
                    "    report_path: ./reports/flawfinder.txt",
                    "  splint:",
                    "    enabled: true",
                    "    mode: import",
                    "    report_path: ./reports/splint.txt",
                    "  cppdepend:",
                    "    enabled: true",
                    "    mode: import",
                    "    report_path: ./reports/cppdepend.xml",
                    "  coverity:",
                    "    enabled: true",
                    "    mode: import",
                    "    report_path: ./reports/coverity.json",
                    "",
                    "reference_docs:",
                    "  first_review:",
                    "    initial_prompt_docx: ./sesip source/Initial prompt.docx",
                    "    false_positive_prompt_docx: ./sesip source/False positives prompt.docx",
                    "    sesip_test_plan_pdf: ./sesip source/NXP_AW692-AVA_TP_v1.1.pdf",
                    "",
                    "ai:",
                    f"  provider: {provider}",
                    f"  model: {provider}-v1",
                    "  chunk_size: 120",
                    "  blind_review_rounds: 2",
                    "",
                    "output:",
                    "  dir: ./review-output",
                ]
            ),
            encoding="utf-8",
        )

    def test_collect_normalizes_reports(self) -> None:
        config = load_config(self.config_path)
        output_dirs = ensure_output_layout(config.output.dir)
        collector = Collector(config, output_dirs, PipelineLogger(output_dirs["logs"] / "pipeline.log"))
        findings, tool_runs = collector.collect()

        self.assertEqual(len(tool_runs), 5)
        self.assertGreaterEqual(len(findings), 8)
        cppcheck_null = next(item for item in findings if item["rule_id"] == "nullPointer")
        self.assertEqual(cppcheck_null["severity"], "high")
        self.assertEqual(cppcheck_null["file"], "src/parser.c")
        self.assertIn("strcpy", cppcheck_null["snippet"])

    def test_collect_preprocesses_reference_pack(self) -> None:
        config = load_config(self.config_path)
        output_dirs = ensure_output_layout(config.output.dir)
        collector = Collector(config, output_dirs, PipelineLogger(output_dirs["logs"] / "pipeline.log"))
        collector.collect()

        references_dir = output_dirs["input"] / "references"
        initial_prompt = (references_dir / "initial_prompt.txt").read_text(encoding="utf-8")
        false_positive_prompt = (references_dir / "false_positive_prompt.txt").read_text(encoding="utf-8")
        sesip_excerpt = (references_dir / "sesip_test_plan_excerpt.txt").read_text(encoding="utf-8")
        reference_index = (references_dir / "reference_index.md").read_text(encoding="utf-8")

        self.assertIn("Observed facts", initial_prompt)
        self.assertIn("Validation result", false_positive_prompt)
        self.assertIn("Vulnerabilities Categorization", sesip_excerpt)
        self.assertIn("Code Analysis Background", sesip_excerpt)
        self.assertIn("First Review Reference Index", reference_index)

    def test_flawfinder_adapter_warns_on_unparsed_nonempty_lines(self) -> None:
        flawfinder_report = self.workdir / "reports" / "flawfinder.txt"
        flawfinder_report.write_text(
            "Flawfinder native header line\n" + flawfinder_report.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        config = load_config(self.config_path)
        output_dirs = ensure_output_layout(config.output.dir)
        collector = Collector(config, output_dirs, PipelineLogger(output_dirs["logs"] / "pipeline.log"))
        _findings, tool_runs = collector.collect()
        flawfinder_run = next(item for item in tool_runs if item.tool == "flawfinder")

        self.assertEqual(len(flawfinder_run.warnings), 1)
        self.assertIn("Skipped 1 non-empty flawfinder lines", flawfinder_run.warnings[0])

    def test_dedup_detects_close_findings(self) -> None:
        left = {"file": "src/parser.c", "line": 12, "category": "buffer", "message": "strcpy overflow", "function": "parse_request"}
        right = {"file": "src/parser.c", "line": 13, "category": "buffer", "message": "sprintf overflow", "function": "parse_request"}
        other = {"file": "src/parser.c", "line": 40, "category": "design", "message": "too many paths", "function": "parse_request"}

        self.assertTrue(are_duplicates(left, right))
        self.assertFalse(are_duplicates(left, other))

    def test_missing_reference_doc_fails_validation(self) -> None:
        broken_config_path = self.workdir / "review_config_missing_ref.yaml"
        broken_config_path.write_text(
            self.config_path.read_text(encoding="utf-8").replace(
                "./sesip source/NXP_AW692-AVA_TP_v1.1.pdf",
                "./sesip source/does-not-exist.pdf",
            ),
            encoding="utf-8",
        )

        with self.assertRaises(ConfigError):
            load_config(broken_config_path)

    def test_cli_all_generates_reports(self) -> None:
        exit_code = main(["all", "--config", str(self.config_path)])
        self.assertEqual(exit_code, 0)

        output_dir = self.workdir / "review-output"
        final_findings = load_json(output_dir / "final" / "final_findings.json")
        manifest = load_json(output_dir / "run_manifest.json")
        report_text = (output_dir / "final" / "final_code_review_report.md").read_text(encoding="utf-8")
        blind_summary = (output_dir / "ai-analysis" / "blind-review" / "blind_review_summary.md").read_text(encoding="utf-8")
        round1_report = (output_dir / "ai-analysis" / "round1" / "detailed_review_round1.md").read_text(encoding="utf-8")
        false_positive_review = load_json(output_dir / "ai-analysis" / "round1" / "false_positive_review.json")

        self.assertTrue(final_findings)
        self.assertIn("stage_status", manifest)
        self.assertIn("Final Code Review Report", report_text)
        self.assertIn("Blind Review Summary", blind_summary)
        self.assertIn("False-Positive Review Results", round1_report)
        self.assertTrue(false_positive_review)
        self.assertTrue(any(item["final_severity"] in {"high", "critical"} for item in final_findings))
        titles = {item["title"] for item in final_findings}
        self.assertIn("strcpy", titles)
        self.assertIn("sprintf", titles)
        self.assertTrue((output_dir / "final" / "final_code_review.html").exists())
        self.assertTrue((output_dir / "final" / "final_code_review.pdf").exists())

    def test_hosted_codex_mode_generates_prompt_packs(self) -> None:
        self._write_config("codex")
        exit_code = main(["all", "--config", str(self.config_path)])
        self.assertEqual(exit_code, 0)

        output_dir = self.workdir / "review-output"
        prompt_dir = output_dir / "ai-analysis" / "prompts"
        round1_report = (output_dir / "ai-analysis" / "round1" / "detailed_review_round1.md").read_text(encoding="utf-8")
        blind_summary = (output_dir / "ai-analysis" / "blind-review" / "blind_review_summary.md").read_text(encoding="utf-8")
        false_positive_review = load_json(output_dir / "ai-analysis" / "round1" / "false_positive_review.json")

        self.assertTrue((prompt_dir / "round1_prompt.md").exists())
        self.assertTrue((prompt_dir / "round1_main_review_prompt.md").exists())
        self.assertTrue((prompt_dir / "round1_false_positive_prompt.md").exists())
        self.assertTrue((prompt_dir / "source_recheck_prompt.md").exists())
        self.assertTrue((prompt_dir / "blind_review_prompt_1.md").exists())
        self.assertTrue((prompt_dir / "blind_review_prompt_2.md").exists())
        self.assertIn("Hosted-agent prompt generated", round1_report)
        self.assertIn("Hosted-agent prompts generated", blind_summary)
        self.assertEqual(false_positive_review, [])

    def test_plugin_manifest_and_wrapper(self) -> None:
        plugin_manifest = ROOT / "plugins" / "code-review-assistant" / ".codex-plugin" / "plugin.json"
        root_plugin_manifest = ROOT / ".claude-plugin" / "plugin.json"
        marketplace_manifest = ROOT / ".agents" / "plugins" / "marketplace.json"
        plugin_script = ROOT / "plugins" / "code-review-assistant" / "scripts" / "review.py"
        internal_flawfinder_skill = ROOT / "plugins" / "code-review-assistant" / "skills" / "tool-flawfinder" / "SKILL.md"
        code_analysis_skill = ROOT / "plugins" / "code-review-assistant" / "commands" / "code_analysis" / "SKILL.md"
        add_command_skill = ROOT / "plugins" / "code-review-assistant" / "commands" / "add" / "SKILL.md"
        plugin_payload = json.loads(plugin_manifest.read_text(encoding="utf-8"))
        root_plugin_payload = json.loads(root_plugin_manifest.read_text(encoding="utf-8"))
        marketplace_payload = json.loads(marketplace_manifest.read_text(encoding="utf-8"))
        code_analysis_text = code_analysis_skill.read_text(encoding="utf-8")

        self.assertEqual(plugin_payload["name"], "code-review-assistant")
        self.assertEqual(plugin_payload["commands"], "./commands")
        self.assertEqual(plugin_payload["skills"], "./skills/")
        self.assertEqual(root_plugin_payload["name"], "code-review-assistant")
        self.assertEqual(root_plugin_payload["commands"], "./plugins/code-review-assistant/commands")
        self.assertEqual(root_plugin_payload["skills"], "./plugins/code-review-assistant/skills")
        self.assertEqual(marketplace_payload["plugins"][0]["source"], "./.")
        self.assertTrue(internal_flawfinder_skill.exists())
        self.assertTrue(add_command_skill.exists())
        self.assertIn("$tool-flawfinder", code_analysis_text)
        self.assertIn("--flawfinder-report", code_analysis_text)

        result = subprocess.run(
            [sys.executable, str(plugin_script), "all", "--config", str(self.config_path)],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

    def test_plugin_add_command_registers_existing_reports(self) -> None:
        plugin_script = ROOT / "plugins" / "code-review-assistant" / "scripts" / "review.py"
        output_dir = self.workdir / "added-output"
        config_path = output_dir / "review.auto.yaml"
        cppcheck_report = self.workdir / "reports" / "cppcheck.xml"
        flawfinder_report = self.workdir / "reports" / "flawfinder.txt"

        result = subprocess.run(
            [
                sys.executable,
                str(plugin_script),
                "/code-review-assistant:add",
                "cppcheck",
                str(cppcheck_report),
                "--project-root",
                str(self.workdir / "sample_project"),
                "--output-dir",
                str(output_dir),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Added cppcheck report", result.stdout)
        self.assertTrue(config_path.exists())
        self.assertTrue((output_dir / "raw-reports" / "cppcheck" / "cppcheck.xml").exists())
        config = load_config(config_path)
        enabled_tools = config.enabled_tools()
        self.assertEqual(set(enabled_tools), {"cppcheck"})
        self.assertEqual(enabled_tools["cppcheck"].report_path, output_dir / "raw-reports" / "cppcheck" / "cppcheck.xml")

        result = subprocess.run(
            [
                sys.executable,
                str(plugin_script),
                "/code-review-assistant:add",
                "flawfinder",
                str(flawfinder_report),
                "--config",
                str(config_path),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("Added flawfinder report", result.stdout)
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.txt").exists())
        config = load_config(config_path)
        self.assertEqual(set(config.enabled_tools()), {"cppcheck", "flawfinder"})

        result = subprocess.run(
            [sys.executable, str(plugin_script), "collect", "--config", str(config_path)],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        findings = load_json(output_dir / "normalized" / "findings_merged.json")
        self.assertTrue(any(item["tool"] == "cppcheck" for item in findings))
        self.assertTrue(any(item["tool"] == "flawfinder" for item in findings))

    def test_plugin_path_first_mode_generates_output_under_target(self) -> None:
        plugin_script = ROOT / "plugins" / "code-review-assistant" / "scripts" / "review.py"
        fake_flawfinder = self.workdir / "fake_flawfinder.py"
        fake_flawfinder.write_text(
            "\n".join(
                [
                    "import sys",
                    "print('src/parser.c:13: [4] (buffer) strcpy: Does not check for buffer overflows when copying input.')",
                    "print('src/parser.c:18: [4] (buffer) sprintf: Does not check for buffer overflows in formatted output.')",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        target_file = self.workdir / "sample_project" / "src" / "parser.c"
        output_dir = target_file.parent / f"{target_file.name}.code-review-assistant"
        result = subprocess.run(
            [
                sys.executable,
                str(plugin_script),
                "/code-review-assistant:code_analysis",
                str(target_file),
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fake_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("[1/7] Running flawfinder", result.stdout)
        self.assertIn("[7/7] Exporting final reports", result.stdout)
        self.assertTrue((output_dir / "review.auto.yaml").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.standard.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.detailed.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.high-risk.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "manifest.json").exists())
        self.assertTrue((output_dir / "normalized" / "findings_merged.json").exists())
        self.assertTrue((output_dir / "final" / "final_findings.json").exists())

    def test_plugin_path_first_mode_directory_target_omits_unsupported_exclude(self) -> None:
        plugin_script = ROOT / "plugins" / "code-review-assistant" / "scripts" / "review.py"
        fake_flawfinder = self.workdir / "fake_flawfinder_dir.py"
        fake_flawfinder.write_text(
            "\n".join(
                [
                    "import sys",
                    "if any(arg.startswith('--exclude') for arg in sys.argv[1:]):",
                    "    print('unsupported option --exclude', file=sys.stderr)",
                    "    raise SystemExit(16)",
                    "print('src/parser.c:13: [4] (buffer) strcpy: Does not check for buffer overflows when copying input.')",
                    "print('src/parser.c:18: [4] (buffer) sprintf: Does not check for buffer overflows in formatted output.')",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        target_dir = self.workdir / "sample_project"
        output_dir = target_dir / "code-review-assistant-output"
        result = subprocess.run(
            [
                sys.executable,
                str(plugin_script),
                "/code-review-assistant:code_analysis",
                str(target_dir),
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fake_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("[1/7] Running flawfinder", result.stdout)
        self.assertIn("[7/7] Exporting final reports", result.stdout)
        stderr_log = output_dir / "logs" / "flawfinder" / "standard_import.stderr.log"
        self.assertTrue(stderr_log.exists())
        self.assertEqual(stderr_log.read_text(encoding="utf-8"), "")
        self.assertTrue((output_dir / "review.auto.yaml").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.standard.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.detailed.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "flawfinder.high-risk.txt").exists())
        self.assertTrue((output_dir / "raw-reports" / "flawfinder" / "manifest.json").exists())
        self.assertTrue((output_dir / "final" / "final_findings.json").exists())

    def test_flawfinder_matrix_script_generates_profiles(self) -> None:
        matrix_script = (
            ROOT
            / "plugins"
            / "code-review-assistant"
            / "skills"
            / "tool-flawfinder"
            / "scripts"
            / "run_flawfinder_matrix.py"
        )
        fake_flawfinder = self.workdir / "fake_flawfinder_matrix.py"
        fake_flawfinder.write_text(
            "\n".join(
                [
                    "import sys",
                    "args = sys.argv[1:]",
                    "is_data = '--dataonly' in args and '--singleline' in args",
                    "is_high = any(arg.startswith('--minlevel=') for arg in args)",
                    "if is_high:",
                    "    print('src/parser.c:18: [5] (buffer) sprintf: High-risk format call.')",
                    "elif is_data:",
                    "    print('src/parser.c:13: [4] (buffer) strcpy: Does not check bounds.')",
                    "    print('src/parser.c:18: [2] (buffer) sprintf: Medium-risk format call.')",
                    "else:",
                    "    print('Flawfinder detailed native report')",
                    "    print('src/parser.c:13: [4] (buffer) strcpy: Does not check bounds.')",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        output_dir = self.workdir / "matrix-output"
        result = subprocess.run(
            [
                sys.executable,
                str(matrix_script),
                "--target",
                str(self.workdir / "sample_project"),
                "--output-dir",
                str(output_dir),
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fake_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        report_dir = output_dir / "raw-reports" / "flawfinder"
        manifest_path = report_dir / "manifest.json"
        manifest = load_json(manifest_path)
        profile_by_name = {item["name"]: item for item in manifest["profiles"]}

        self.assertEqual(manifest["status"], "success")
        self.assertTrue((report_dir / "flawfinder.standard.txt").exists())
        self.assertTrue((report_dir / "flawfinder.detailed.txt").exists())
        self.assertTrue((report_dir / "flawfinder.high-risk.txt").exists())
        self.assertTrue(profile_by_name["standard_import"]["success"])
        self.assertTrue(profile_by_name["detailed_native"]["success"])
        self.assertTrue(profile_by_name["high_risk_view"]["success"])
        self.assertTrue(profile_by_name["high_risk_view"]["native_supported"])
        self.assertFalse(profile_by_name["high_risk_view"]["derived"])

    def test_flawfinder_matrix_script_falls_back_when_high_risk_flag_unsupported(self) -> None:
        matrix_script = (
            ROOT
            / "plugins"
            / "code-review-assistant"
            / "skills"
            / "tool-flawfinder"
            / "scripts"
            / "run_flawfinder_matrix.py"
        )
        fake_flawfinder = self.workdir / "fake_flawfinder_matrix_unsupported.py"
        fake_flawfinder.write_text(
            "\n".join(
                [
                    "import sys",
                    "args = sys.argv[1:]",
                    "is_data = '--dataonly' in args and '--singleline' in args",
                    "is_high = any(arg.startswith('--minlevel=') for arg in args)",
                    "if is_high:",
                    "    print('unknown option --minlevel=4', file=sys.stderr)",
                    "    raise SystemExit(2)",
                    "if is_data:",
                    "    print('src/parser.c:13: [2] (buffer) strcpy: Medium severity.')",
                    "    print('src/parser.c:18: [5] (buffer) sprintf: Critical-like severity.')",
                    "else:",
                    "    print('Flawfinder detailed native report')",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        output_dir = self.workdir / "matrix-output-unsupported"
        result = subprocess.run(
            [
                sys.executable,
                str(matrix_script),
                "--target",
                str(self.workdir / "sample_project"),
                "--output-dir",
                str(output_dir),
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fake_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        report_dir = output_dir / "raw-reports" / "flawfinder"
        manifest = load_json(report_dir / "manifest.json")
        profile_by_name = {item["name"]: item for item in manifest["profiles"]}
        high_risk_text = (report_dir / "flawfinder.high-risk.txt").read_text(encoding="utf-8")

        self.assertEqual(manifest["status"], "success")
        self.assertIn("[5]", high_risk_text)
        self.assertNotIn("[2]", high_risk_text)
        self.assertTrue(profile_by_name["high_risk_view"]["success"])
        self.assertFalse(profile_by_name["high_risk_view"]["native_supported"])
        self.assertTrue(profile_by_name["high_risk_view"]["derived"])
        self.assertTrue((output_dir / "logs" / "flawfinder" / "high_risk_view.stderr.log").exists())

    def test_flawfinder_matrix_script_writes_manifest_when_profile_fails(self) -> None:
        matrix_script = (
            ROOT
            / "plugins"
            / "code-review-assistant"
            / "skills"
            / "tool-flawfinder"
            / "scripts"
            / "run_flawfinder_matrix.py"
        )
        fake_flawfinder = self.workdir / "fake_flawfinder_matrix_failure.py"
        fake_flawfinder.write_text(
            "\n".join(
                [
                    "import sys",
                    "args = sys.argv[1:]",
                    "is_data = '--dataonly' in args and '--singleline' in args",
                    "is_high = any(arg.startswith('--minlevel=') for arg in args)",
                    "if is_data:",
                    "    if is_high:",
                    "        print('src/parser.c:18: [5] (buffer) sprintf: High-risk format call.')",
                    "    else:",
                    "        print('src/parser.c:13: [4] (buffer) strcpy: Does not check bounds.')",
                    "else:",
                    "    print('detailed profile failed intentionally', file=sys.stderr)",
                    "    raise SystemExit(9)",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        output_dir = self.workdir / "matrix-output-failure"
        result = subprocess.run(
            [
                sys.executable,
                str(matrix_script),
                "--target",
                str(self.workdir / "sample_project"),
                "--output-dir",
                str(output_dir),
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fake_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertNotEqual(result.returncode, 0)
        report_dir = output_dir / "raw-reports" / "flawfinder"
        manifest = load_json(report_dir / "manifest.json")
        profile_by_name = {item["name"]: item for item in manifest["profiles"]}
        detailed_log = output_dir / "logs" / "flawfinder" / "detailed_native.stderr.log"

        self.assertEqual(manifest["status"], "failed")
        self.assertFalse(profile_by_name["detailed_native"]["success"])
        self.assertEqual(profile_by_name["detailed_native"]["returncode"], 9)
        self.assertTrue(detailed_log.exists())
        self.assertIn("failed intentionally", detailed_log.read_text(encoding="utf-8"))

    def test_plugin_path_first_mode_uses_prebuilt_flawfinder_report(self) -> None:
        plugin_script = ROOT / "plugins" / "code-review-assistant" / "scripts" / "review.py"
        fail_flawfinder = self.workdir / "fail_flawfinder.py"
        fail_flawfinder.write_text(
            "\n".join(
                [
                    "raise SystemExit(77)",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        target_file = self.workdir / "sample_project" / "src" / "parser.c"
        output_dir = target_file.parent / f"{target_file.name}.code-review-assistant"
        report_dir = output_dir / "raw-reports" / "flawfinder"
        report_dir.mkdir(parents=True, exist_ok=True)

        canonical = report_dir / "flawfinder.standard.txt"
        detailed = report_dir / "flawfinder.detailed.txt"
        high_risk = report_dir / "flawfinder.high-risk.txt"
        manifest = report_dir / "manifest.json"
        canonical.write_text(
            "\n".join(
                [
                    "src/parser.c:13: [4] (buffer) strcpy: Does not check for buffer overflows when copying input.",
                    "src/parser.c:18: [4] (buffer) sprintf: Does not check for buffer overflows in formatted output.",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        detailed.write_text("Flawfinder detailed native report\n", encoding="utf-8")
        high_risk.write_text(
            "src/parser.c:18: [5] (buffer) sprintf: Does not check for buffer overflows in formatted output.\n",
            encoding="utf-8",
        )
        manifest.write_text(
            json.dumps(
                {
                    "tool": "flawfinder",
                    "status": "success",
                    "profiles": [],
                }
            ),
            encoding="utf-8",
        )

        result = subprocess.run(
            [
                sys.executable,
                str(plugin_script),
                "/code-review-assistant:code_analysis",
                str(target_file),
                "--flawfinder-report",
                str(canonical),
                "--skip-flawfinder",
                "--flawfinder-bin",
                sys.executable,
                "--flawfinder-arg",
                str(fail_flawfinder),
            ],
            cwd=self.workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("[1/7] Using pre-generated flawfinder report", result.stdout)
        self.assertTrue((output_dir / "review.auto.yaml").exists())
        self.assertTrue((output_dir / "normalized" / "findings_merged.json").exists())
        self.assertTrue((output_dir / "final" / "final_findings.json").exists())

        prompt_text = (output_dir / "ai-analysis" / "prompts" / "round1_prompt.md").read_text(encoding="utf-8")
        self.assertIn(str(manifest), prompt_text)
        self.assertIn(str(detailed), prompt_text)
        self.assertIn(str(high_risk), prompt_text)


if __name__ == "__main__":
    unittest.main()
