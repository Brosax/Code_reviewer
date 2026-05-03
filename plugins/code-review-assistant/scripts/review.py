from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

import yaml


STAGE_COMMANDS = {"collect", "first-pass", "source-pass", "blind-review", "merge", "export", "all"}
SUPPORTED_TOOLS = ("cppcheck", "flawfinder", "splint", "cppdepend", "coverity")
COMMAND_ALIASES = {
    "review",
    "/review",
    "code_analysis",
    "/code_analysis",
    "code-review-assistant:code_analysis",
    "/code-review-assistant:code_analysis",
}
ADD_COMMAND_ALIASES = {
    "add",
    "/add",
    "code-review-assistant:add",
    "/code-review-assistant:add",
}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _normalize_args(argv: list[str]) -> list[str]:
    if argv and argv[0] in COMMAND_ALIASES:
        return argv[1:]
    return argv


def _default_output_dir(target: Path) -> Path:
    if target.is_dir():
        return target / "code-review-assistant-output"
    return target.parent / f"{target.name}.code-review-assistant"


def _default_model(provider: str) -> str:
    return {
        "heuristic": "heuristic-v1",
        "codex": "codex-hosted",
        "claude_code": "claude-code-hosted",
    }.get(provider, f"{provider}-v1")


def _reference_docs(repo_root: Path) -> dict[str, Path]:
    reference_root = repo_root / "sesip source"
    return {
        "initial_prompt_docx": reference_root / "Initial prompt.docx",
        "false_positive_prompt_docx": reference_root / "False positives prompt.docx",
        "sesip_test_plan_pdf": reference_root / "NXP_AW692-AVA_TP_v1.1.pdf",
    }


def _build_direct_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="/code-review-assistant:code_analysis",
        description="Run the flawfinder-assisted review pipeline for a code file or directory.",
    )
    parser.add_argument("target", help="Code file or source directory to review.")
    parser.add_argument(
        "--provider",
        choices=("heuristic", "codex", "claude_code"),
        default="heuristic",
        help="AI provider used after flawfinder import. Default: heuristic.",
    )
    parser.add_argument("--model", help="Optional AI model override.")
    parser.add_argument(
        "--blind-review-rounds",
        type=int,
        default=2,
        help="Blind review rounds for later stages. Default: 2.",
    )
    parser.add_argument(
        "--output-dir",
        help="Optional output directory override. Default is a subdirectory next to the target.",
    )
    parser.add_argument(
        "--flawfinder-bin",
        default="flawfinder",
        help="Flawfinder executable or wrapper path. Default: flawfinder.",
    )
    parser.add_argument(
        "--flawfinder-report",
        help="Optional pre-generated canonical flawfinder report path. If set, wrapper imports this report instead of executing flawfinder.",
    )
    parser.add_argument(
        "--skip-flawfinder",
        action="store_true",
        help="Skip internal flawfinder execution branch. Use with --flawfinder-report.",
    )
    parser.add_argument(
        "--flawfinder-arg",
        action="append",
        default=[],
        help="Extra argument passed to the flawfinder executable. May be repeated.",
    )
    parser.add_argument(
        "--project-info",
        help="Optional project background markdown/text file to attach to the generated config.",
    )
    return parser


def _build_add_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="/code-review-assistant:add",
        description="Add an existing static-analysis report to a review.auto.yaml config.",
    )
    parser.add_argument("tool", choices=SUPPORTED_TOOLS, help="Tool that generated the report.")
    parser.add_argument("report", help="Existing report file to add.")
    parser.add_argument(
        "--config",
        help="Config file to update. Defaults to <output-dir>/review.auto.yaml when --project-root is used.",
    )
    parser.add_argument(
        "--project-root",
        help="Project source root. Required when creating a new config.",
    )
    parser.add_argument(
        "--output-dir",
        help="Review output directory. Defaults to <project-root>/code-review-assistant-output when creating a new config.",
    )
    parser.add_argument(
        "--provider",
        choices=("heuristic", "codex", "claude_code"),
        help="AI provider for newly created configs. Existing configs keep their provider unless this is set.",
    )
    parser.add_argument("--model", help="Optional AI model override.")
    parser.add_argument(
        "--blind-review-rounds",
        type=int,
        help="Blind review rounds for newly created configs or explicit updates.",
    )
    parser.add_argument(
        "--project-info",
        help="Optional project background markdown/text file to attach to the config.",
    )
    parser.add_argument(
        "--evidence-artifact",
        action="append",
        default=[],
        help="Extra evidence file to copy beside the report and reference from AI config. May be repeated.",
    )
    return parser


def _empty_tools_payload() -> dict[str, dict[str, object]]:
    return {name: {"enabled": False, "mode": "import", "report_path": None} for name in SUPPORTED_TOOLS}


def _auto_config_payload(
    *,
    project_root: Path,
    tool_reports: dict[str, Path],
    flawfinder_evidence_artifacts: list[Path],
    output_dir: Path,
    provider: str,
    model: str,
    blind_review_rounds: int,
    project_info: Path | None,
    reference_docs: dict[str, Path],
) -> dict:
    tools = _empty_tools_payload()
    for name, report_path in tool_reports.items():
        tools[name] = {"enabled": True, "mode": "import", "report_path": str(report_path)}
    return {
        "project": {
            "root": str(project_root),
            "language": "c_cpp",
            "build_info": None,
            "project_info": str(project_info) if project_info is not None else None,
        },
        "tools": tools,
        "reference_docs": {
            "first_review": {
                "initial_prompt_docx": str(reference_docs["initial_prompt_docx"]),
                "false_positive_prompt_docx": str(reference_docs["false_positive_prompt_docx"]),
                "sesip_test_plan_pdf": str(reference_docs["sesip_test_plan_pdf"]),
            }
        },
        "ai": {
            "provider": provider,
            "model": model,
            "chunk_size": 120,
            "blind_review_rounds": blind_review_rounds,
            "temperature": 0.1,
            "max_tokens": 4000,
            "flawfinder_evidence_artifacts": [str(path) for path in flawfinder_evidence_artifacts],
        },
        "output": {"dir": str(output_dir)},
    }


def _write_auto_config(
    config_path: Path,
    *,
    project_root: Path,
    tool_reports: dict[str, Path],
    flawfinder_evidence_artifacts: list[Path],
    output_dir: Path,
    provider: str,
    model: str,
    blind_review_rounds: int,
    project_info: Path | None,
    reference_docs: dict[str, Path],
) -> None:
    payload = _auto_config_payload(
        project_root=project_root,
        tool_reports=tool_reports,
        flawfinder_evidence_artifacts=flawfinder_evidence_artifacts,
        output_dir=output_dir,
        provider=provider,
        model=model,
        blind_review_rounds=blind_review_rounds,
        project_info=project_info,
        reference_docs=reference_docs,
    )
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def _run_flawfinder_matrix(
    *,
    target: Path,
    output_dir: Path,
    repo_root: Path,
    flawfinder_bin: str,
    flawfinder_args: list[str],
) -> None:
    matrix_script = repo_root / "plugins" / "code-review-assistant" / "skills" / "tool-flawfinder" / "scripts" / "run_flawfinder_matrix.py"
    command = [
        sys.executable,
        str(matrix_script),
        "--target",
        str(target),
        "--output-dir",
        str(output_dir),
        "--flawfinder-bin",
        flawfinder_bin,
    ]
    for item in flawfinder_args:
        command.extend(["--flawfinder-arg", item])

    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", check=False)
    if result.stdout:
        print(result.stdout.rstrip())
    if result.returncode != 0:
        if result.stderr:
            print(result.stderr.rstrip(), file=sys.stderr)
        raise RuntimeError(
            f"flawfinder matrix generation exited with code {result.returncode}. "
            f"See {output_dir / 'logs' / 'flawfinder'} for stderr output."
        )


def _collect_flawfinder_evidence_artifacts(report_path: Path, output_dir: Path) -> list[Path]:
    candidates: list[Path] = []
    evidence_filenames = (
        "manifest.json",
        "flawfinder.detailed.txt",
        "flawfinder.high-risk.txt",
    )
    for base_dir in (report_path.parent, output_dir / "raw-reports" / "flawfinder"):
        for filename in evidence_filenames:
            candidate = (base_dir / filename).resolve()
            if candidate.exists():
                candidates.append(candidate)

    deduped: list[Path] = []
    seen: set[Path] = set()
    for item in candidates:
        if item in seen:
            continue
        seen.add(item)
        deduped.append(item)
    return deduped


def _resolve_config_path(config_dir: Path, raw_value: object) -> Path | None:
    if raw_value in (None, ""):
        return None
    path = Path(str(raw_value))
    if path.is_absolute():
        return path
    return (config_dir / path).resolve()


def _copy_report_artifact(source: Path, output_dir: Path, tool: str) -> Path:
    destination_dir = output_dir / "raw-reports" / tool
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = (destination_dir / source.name).resolve()
    if source.resolve() != destination:
        shutil.copy2(source, destination)
    return destination


def _copy_evidence_artifacts(paths: list[str], output_dir: Path, tool: str, parser: argparse.ArgumentParser) -> list[Path]:
    copied: list[Path] = []
    for raw_path in paths:
        source = Path(raw_path).resolve()
        if not source.exists():
            parser.error(f"Evidence artifact does not exist: {source}")
        copied.append(_copy_report_artifact(source, output_dir, tool))
    return copied


def _unique_paths(paths: list[Path]) -> list[Path]:
    deduped: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        deduped.append(resolved)
    return deduped


def _load_config_payload(config_path: Path) -> dict:
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise RuntimeError(f"Config root must be a mapping: {config_path}")
    return payload


def _update_payload_for_added_report(
    payload: dict,
    *,
    parser: argparse.ArgumentParser,
    args: argparse.Namespace,
    config_path: Path,
    repo_root: Path,
    copied_report: Path,
    copied_evidence: list[Path],
) -> tuple[dict, Path]:
    config_dir = config_path.parent
    reference_docs = _reference_docs(repo_root)

    project_section = payload.setdefault("project", {})
    if not isinstance(project_section, dict):
        parser.error("Config section 'project' must be a mapping.")
    if args.project_root:
        project_root = Path(args.project_root).resolve()
        project_section["root"] = str(project_root)
    else:
        project_root = _resolve_config_path(config_dir, project_section.get("root"))
    if project_root is None:
        parser.error("--project-root is required when creating a new add config.")
    if not project_root.exists():
        parser.error(f"Project root does not exist: {project_root}")
    project_section.setdefault("language", "c_cpp")
    project_section.setdefault("build_info", None)
    if args.project_info:
        project_info = Path(args.project_info).resolve()
        if not project_info.exists():
            parser.error(f"Project info file does not exist: {project_info}")
        project_section["project_info"] = str(project_info)
    else:
        project_section.setdefault("project_info", None)

    output_section = payload.setdefault("output", {})
    if not isinstance(output_section, dict):
        parser.error("Config section 'output' must be a mapping.")
    if args.output_dir:
        output_dir = Path(args.output_dir).resolve()
        output_section["dir"] = str(output_dir)
    else:
        output_dir = _resolve_config_path(config_dir, output_section.get("dir"))
        if output_dir is None:
            output_dir = project_root / "code-review-assistant-output"
            output_section["dir"] = str(output_dir)

    tools_section = payload.setdefault("tools", {})
    if not isinstance(tools_section, dict):
        parser.error("Config section 'tools' must be a mapping.")
    for tool_name, tool_payload in _empty_tools_payload().items():
        tools_section.setdefault(tool_name, tool_payload)
    tool_section = tools_section.setdefault(args.tool, {"enabled": False, "mode": "import", "report_path": None})
    if not isinstance(tool_section, dict):
        parser.error(f"Config section 'tools.{args.tool}' must be a mapping.")
    tool_section["enabled"] = True
    tool_section["mode"] = "import"
    tool_section["report_path"] = str(copied_report)

    reference_section = payload.setdefault("reference_docs", {})
    if not isinstance(reference_section, dict):
        parser.error("Config section 'reference_docs' must be a mapping.")
    first_review = reference_section.setdefault("first_review", {})
    if not isinstance(first_review, dict):
        parser.error("Config section 'reference_docs.first_review' must be a mapping.")
    first_review.setdefault("initial_prompt_docx", str(reference_docs["initial_prompt_docx"]))
    first_review.setdefault("false_positive_prompt_docx", str(reference_docs["false_positive_prompt_docx"]))
    first_review.setdefault("sesip_test_plan_pdf", str(reference_docs["sesip_test_plan_pdf"]))

    ai_section = payload.setdefault("ai", {})
    if not isinstance(ai_section, dict):
        parser.error("Config section 'ai' must be a mapping.")
    if args.provider:
        ai_section["provider"] = args.provider
    provider = str(ai_section.get("provider", "heuristic"))
    ai_section["provider"] = provider
    if args.model:
        ai_section["model"] = args.model
    ai_section.setdefault("model", _default_model(provider))
    ai_section.setdefault("chunk_size", 120)
    if args.blind_review_rounds is not None:
        ai_section["blind_review_rounds"] = args.blind_review_rounds
    ai_section.setdefault("blind_review_rounds", 2)
    ai_section.setdefault("temperature", 0.1)
    ai_section.setdefault("max_tokens", 4000)

    existing_evidence = [
        resolved
        for item in ai_section.get("flawfinder_evidence_artifacts") or []
        if (resolved := _resolve_config_path(config_dir, item)) is not None
    ]
    evidence = existing_evidence + copied_evidence
    if args.tool == "flawfinder":
        evidence.extend(_collect_flawfinder_evidence_artifacts(copied_report, output_dir))
    if evidence:
        ai_section["flawfinder_evidence_artifacts"] = [str(path) for path in _unique_paths(evidence)]

    return payload, output_dir


def _run_add_mode(argv: list[str], repo_root: Path) -> int:
    parser = _build_add_parser()
    args = parser.parse_args(argv)

    report_path = Path(args.report).resolve()
    if not report_path.exists():
        parser.error(f"Report file does not exist: {report_path}")

    if args.config:
        config_path = Path(args.config).resolve()
    else:
        if not args.project_root:
            parser.error("--project-root is required when --config is not provided.")
        output_dir = Path(args.output_dir).resolve() if args.output_dir else Path(args.project_root).resolve() / "code-review-assistant-output"
        config_path = output_dir / "review.auto.yaml"

    payload = _load_config_payload(config_path)

    output_dir: Path
    if args.output_dir:
        output_dir = Path(args.output_dir).resolve()
    else:
        output_section = payload.get("output") if isinstance(payload.get("output"), dict) else {}
        existing_output = _resolve_config_path(config_path.parent, output_section.get("dir")) if output_section else None
        if existing_output is not None:
            output_dir = existing_output
        elif args.project_root:
            output_dir = Path(args.project_root).resolve() / "code-review-assistant-output"
        else:
            parser.error("--output-dir or an existing output.dir is required when --config does not exist.")

    output_dir.mkdir(parents=True, exist_ok=True)
    copied_report = _copy_report_artifact(report_path, output_dir, args.tool)
    copied_evidence = _copy_evidence_artifacts(args.evidence_artifact, output_dir, args.tool, parser)

    payload, output_dir = _update_payload_for_added_report(
        payload,
        parser=parser,
        args=args,
        config_path=config_path,
        repo_root=repo_root,
        copied_report=copied_report,
        copied_evidence=copied_evidence,
    )

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    from app.config import load_config

    load_config(config_path)
    print(f"Added {args.tool} report: {copied_report}")
    print(f"Updated config: {config_path}")
    print(f"Output directory: {output_dir}")
    return 0


def _run_direct_mode(argv: list[str], repo_root: Path) -> int:
    parser = _build_direct_parser()
    args = parser.parse_args(argv)

    target = Path(args.target).resolve()
    if not target.exists():
        parser.error(f"Target path does not exist: {target}")
    if args.project_info:
        project_info = Path(args.project_info).resolve()
        if not project_info.exists():
            parser.error(f"Project info file does not exist: {project_info}")
    else:
        project_info = None

    project_root = target if target.is_dir() else target.parent
    output_dir = Path(args.output_dir).resolve() if args.output_dir else _default_output_dir(target)
    output_dir.mkdir(parents=True, exist_ok=True)
    canonical_report_path = output_dir / "raw-reports" / "flawfinder" / "flawfinder.standard.txt"
    config_path = output_dir / "review.auto.yaml"
    reference_docs = _reference_docs(repo_root)
    model = args.model or _default_model(args.provider)

    if args.skip_flawfinder and not args.flawfinder_report:
        parser.error("--skip-flawfinder requires --flawfinder-report.")
    if args.flawfinder_report:
        report_path = Path(args.flawfinder_report).resolve()
        if not report_path.exists():
            parser.error(f"Flawfinder report does not exist: {report_path}")
    else:
        report_path = canonical_report_path

    print(f"Target: {target}")
    print(f"Output directory: {output_dir}")
    print(f"Generated config: {config_path}")

    if args.flawfinder_report:
        print(f"[1/7] Using pre-generated flawfinder report: {report_path}")
    elif args.skip_flawfinder:
        print("[1/7] Skipping flawfinder execution")
    else:
        print("[1/7] Running flawfinder matrix")
        _run_flawfinder_matrix(
            target=target,
            output_dir=output_dir,
            repo_root=repo_root,
            flawfinder_bin=args.flawfinder_bin,
            flawfinder_args=args.flawfinder_arg,
        )

    flawfinder_evidence_artifacts = _collect_flawfinder_evidence_artifacts(report_path, output_dir)

    _write_auto_config(
        config_path,
        project_root=project_root,
        tool_reports={"flawfinder": report_path},
        flawfinder_evidence_artifacts=flawfinder_evidence_artifacts,
        output_dir=output_dir,
        provider=args.provider,
        model=model,
        blind_review_rounds=args.blind_review_rounds,
        project_info=project_info,
        reference_docs=reference_docs,
    )

    from app.config import load_config
    from app.orchestrator import ReviewOrchestrator

    config = load_config(config_path)
    orchestrator = ReviewOrchestrator(config)
    stages = [
        ("[2/7] Collecting imported findings and reference bundle", orchestrator.run_collection),
        ("[3/7] Running first review", orchestrator.run_first_ai_review),
        ("[4/7] Running source recheck", orchestrator.run_source_recheck),
        ("[5/7] Running blind review", orchestrator.run_blind_reviews),
        ("[6/7] Merging findings", orchestrator.run_merge),
        ("[7/7] Exporting final reports", orchestrator.run_export),
    ]
    for message, runner in stages:
        print(message)
        runner()

    print(f"Review completed. Reports are under: {output_dir}")
    return 0


def main() -> int:
    repo_root = _repo_root()
    sys.path.insert(0, str(repo_root))

    args = _normalize_args(sys.argv[1:])
    if not args:
        print(
            "Usage: /code-review-assistant:code_analysis <path> "
            "[--provider heuristic|codex|claude_code] "
            "or /code-review-assistant:add <tool> <report> "
            "or code_analysis <stage> --config <config-path>",
            file=sys.stderr,
        )
        return 2

    try:
        if args[0] in ADD_COMMAND_ALIASES:
            return _run_add_mode(args[1:], repo_root)
        if args[0] in STAGE_COMMANDS:
            from app.main import main as app_main

            return app_main(args)
        return _run_direct_mode(args, repo_root)
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return exc.code
        raise
    except Exception as exc:  # noqa: BLE001 - CLI should surface failure.
        print(f"Execution failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
