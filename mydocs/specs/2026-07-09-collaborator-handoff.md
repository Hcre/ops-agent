# Collaborator Handoff: OpsAgent P1+ / Runtime Skills / Shell Entry

Date: 2026-07-09
Branch: codex-ops-agent-shell-p1

## Summary

This branch packages the current OpsAgent development state for collaborator review. It focuses on three completed tracks:

1. sdd-riper project workflow integration and project knowledge entrypoints.
2. Runtime ops skill loading based on the s05 architecture.
3. P1+ activation work: audit logging, L2 context accounting, TaskManager lifecycle, advisory hooks, and the new Claude Code style `ops agent` shell entry.

The branch intentionally does not implement the React + FastAPI Web Console yet. That is documented as the next direction in `mydocs/specs/2026-07-07-web-console-kylin-cli-design.md`.

## Main Changes

### Project Workflow And Knowledge

- Added sanitized project entry docs: `AGENTS.md`, `PROJECT_KNOWLEDGE.md`, `.claude/settings.json`.
- Added project codemap and specs under `mydocs/`.
- Added development workflow skills:
  - `skills/sdd-riper-one/`
  - `skills/sdd-riper-one-light/`
  - `skills/codemap/`
  - `skills/new-chat-ready/`

### Runtime Skill Loading

- Added `tools/skill_tools.py` with `load_skill(name)`.
- Registered `load_skill` in `tools/registry.py`.
- Updated `core/system_prompt.py` to inject only runtime ops skill indexes into the system prompt.
- Excludes development skills from runtime prompt injection: `sdd-*`, `codemap`, `new-chat-ready`.
- Added tests in `tests/test_skill_loading.py`.

### Audit / L2 / Hook Activation

- Extended `managers/audit_logger.py` to support the 8-phase lifecycle:
  - `receive`, `perceive`, `reason`, `validate`, `snapshot`, `execute`, `confirm`, `complete`.
- Injected AuditLogger from `main.py` into `AgentLoop`.
- Added audit events across receive, perception, reasoning, permission validation, execution, confirmation, and completion.
- Added L2 context accounting helpers in `core/context_compressor.py`.
- Kept hooks advisory: hook failures or advisory messages do not block execution.
- Added tests in `tests/test_audit_and_l2.py`.

### TaskManager / StateStore P1+

- `core/agent_loop.py` now creates one persisted task per user request.
- Task lifecycle is updated through `pending -> running -> success|blocked|failed`.
- Recent task status is injected into dynamic system reminders.
- Added tests in `tests/test_task_state_activation.py`.

### `ops agent` Shell Entry

- Added `ops_agent_cli.py`.
- Added `pyproject.toml` with console scripts:
  - `ops`
  - `ops-agent`
- Preferred local source entry is now:

```bash
python ops_agent_cli.py agent
```

- Preferred installed entry is:

```bash
ops agent
```

- Added slash commands inside the shell:
  - `/help`
  - `/mode`
  - `/status`
  - `/tasks`
  - `/skills`
  - `/load-skill`
  - `/audit`
  - `/config`
  - `/web status`
  - `/mcp status`
  - `/exit`

## Validation Run Locally

Passing checks:

```text
python -B compile check for core/agent_loop.py, core/system_prompt.py, main.py, ops_agent_cli.py, tools/skill_tools.py, managers/audit_logger.py -> PASS
python ops_agent_cli.py --help -> PASS
python ops_agent_cli.py agent --help -> PASS
python ops_agent_cli.py web -> PASS placeholder
python -m pytest tests/test_task_state_activation.py -q -p no:cacheprovider -> 5 passed
```

Partial checks:

```text
python -m pytest tests/test_skill_loading.py tests/test_audit_and_l2.py tests/test_task_state_activation.py -q -p no:cacheprovider
```

Observed result in the current Windows sandbox:

```text
20 passed, 2 skipped, 6 setup errors
```

The six errors were all pytest temporary-directory permission errors on Windows, not assertion failures. Full `tests/` collection also remains blocked on Windows by the known missing Linux `pwd` module in `security.intent_classifier`.

## Known Limits

- No React frontend exists yet.
- No FastAPI backend exists yet.
- `ops web` is a placeholder for the planned Web Console phase.
- `ops agent` was not launched interactively in this validation pass to avoid entering an LLM/API session.
- Final target validation still needs LoongArch/Kylin execution.

## Suggested Next Steps

1. Review this branch for project hygiene and public-safe docs.
2. Validate on Linux/Kylin where `pwd` exists.
3. Implement FastAPI backend skeleton from `mydocs/specs/2026-07-07-web-console-kylin-cli-design.md`.
4. Implement React Web Console MVP.
5. Add Kylin upload/deployment package.