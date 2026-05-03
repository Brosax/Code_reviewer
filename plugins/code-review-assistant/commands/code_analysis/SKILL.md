---
description: Run the flawfinder-internal-skill-first code analysis pipeline on a file or directory.
argument-hint: "<path> [extra-wrapper-args]"
arguments:
  - target_and_options
allowed-tools:
  - Bash
  - Read
  - Grep
  - Glob
user-invocable: true
disable-model-invocation: false
---

# Code Analysis

Run path-first analysis in two phases:

1. Ensure canonical flawfinder import report exists (generate via internal `$tool-flawfinder` when missing).
2. Run the Python wrapper pipeline with the canonical report pinned.

Arguments from the slash command:

- `$ARGUMENTS`

Execution rules:

1. Treat `$ARGUMENTS` as the exact argument tail after `/code-review-assistant:code_analysis`.
2. Resolve the target path and output directory exactly as the wrapper would:
   - file target default output: `<target-parent>/<target-name>.code-review-assistant`
   - directory target default output: `<target>/code-review-assistant-output`
   - if `--output-dir` is provided, use it.
3. Canonical flawfinder report path is fixed to:
   - `<output-dir>/raw-reports/flawfinder/flawfinder.standard.txt`
4. If canonical report does not exist, run internal skill `$tool-flawfinder` to generate report matrix (`standard`, `detailed`, `high-risk`, `manifest`).
5. After canonical report exists, run wrapper from repo root and pass canonical path explicitly:

```bash
python "${CLAUDE_PLUGIN_ROOT}/plugins/code-review-assistant/scripts/review.py" /code-review-assistant:code_analysis <target> [extra-wrapper-args] --flawfinder-report "<canonical-path>" --skip-flawfinder
```

6. If wrapper path above does not exist, fall back to:

```bash
python "${CLAUDE_PLUGIN_ROOT}/scripts/review.py" /code-review-assistant:code_analysis <target> [extra-wrapper-args] --flawfinder-report "<canonical-path>" --skip-flawfinder
```

7. Do not stop at explaining usage unless command execution itself fails.
8. If internal flawfinder generation fails because `flawfinder` is missing, report that clearly and suggest `--flawfinder-bin <path>`.
9. After completion, summarize:
   - the analyzed target path
   - the generated output directory
   - key report files (canonical + manifest + final report files)

Behavior of the wrapper:

- creates a subdirectory next to the target path
- imports canonical flawfinder report from `--flawfinder-report` when provided
- direct `flawfinder` execution is only fallback behavior
- generates `review.auto.yaml`
- executes `collect -> first-pass -> source-pass -> blind-review -> merge -> export`
- writes all artifacts under that generated subdirectory
