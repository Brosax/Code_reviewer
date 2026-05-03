# Code Review Assistant Plugin

Repo-local Codex / Claude Code plugin for the `Code_reviewer` pipeline.

## What it adds

- A valid `.codex-plugin/plugin.json`
- A compatible `.claude-plugin/plugin.json`
- A compatible repo-root `.claude-plugin/plugin.json`
- A marketplace entry in `.agents/plugins/marketplace.json`
- A compatible root `.claude-plugin/marketplace.json`
- A skill that maps `/code-review-assistant:code_analysis <path>` requests to the local CLI
- Wrapper scripts under `plugins/code-review-assistant/scripts/`

Important packaging detail:

- The marketplace now points to the repository root, not only `plugins/code-review-assistant/`
- This is required because runtime execution depends on `app/` and `sesip source/`, which live at the repo root

## Command wrapper

From the repo root:

```bash
python plugins/code-review-assistant/scripts/review.py /code-review-assistant:code_analysis /path/to/file.c
```

PowerShell:

```powershell
powershell -File plugins/code-review-assistant/scripts/review.ps1 /code-review-assistant:code_analysis C:\path\to\file.c
```

The wrapper will create a subdirectory next to the target path, generate the `flawfinder` report matrix (`standard`, `detailed`, `high-risk`, and `manifest`), generate `review.auto.yaml`, and then execute the full pipeline stage by stage inside that subdirectory.

Add an already generated tool report:

```bash
python plugins/code-review-assistant/scripts/review.py /code-review-assistant:add cppcheck examples/reports/cppcheck.xml --project-root examples/sample_project
```

This copies the report into `code-review-assistant-output/raw-reports/<tool>/`, creates or updates `review.auto.yaml`, and enables the selected tool in import mode. Add more reports by passing `--config <output-dir>/review.auto.yaml`, then run `all` with that config.

The previous config-driven mode is still available:

```bash
python plugins/code-review-assistant/scripts/review.py all --config examples/review_config.yaml
```

## Hosted AI workflow

Set `ai.provider: codex` or `claude_code` in the review config.

The pipeline will generate prompt packs in:

- `review-output/ai-analysis/prompts/round1_prompt.md`
- `review-output/ai-analysis/prompts/source_recheck_prompt.md`
- `review-output/ai-analysis/prompts/blind_review_prompt_1.md`
- `review-output/ai-analysis/prompts/blind_review_prompt_2.md`

If Codex or Claude Code produces review outputs separately, place them in:

- `review-output/input/ai/round1/`
- `review-output/input/ai/source-recheck/`
- `review-output/input/ai/blind-review/`

Then rerun the relevant stage or `all`.

## Claude-Code-Best compatibility

For `claude_code_best/claude-code`, add this local marketplace:

```text
/mnt/c/Users/xiangmin/Desktop/workspace/D_code/Code_reviewer/.claude-plugin/marketplace.json
```

Or add the repository root as a marketplace directory:

```text
/mnt/c/Users/xiangmin/Desktop/workspace/D_code/Code_reviewer
```
