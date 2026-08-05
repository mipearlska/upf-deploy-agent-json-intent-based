# UPF Deployment Agent

LLM-based deployment agent for 5G UPF (Discovery & Grounding → Planning & Manifest
Synthesis → Execution & Verification). See `UPF_Deployment_Agent_Design.md` for the full
design and `CLAUDE.md` for developer guidance.

## Environment Setup

This project uses [**uv**](https://docs.astral.sh/uv/) for dependency management. The
committed `pyproject.toml` + `uv.lock` pin every package to an exact version, so every
clone gets an identical environment. Python **3.12** is required (pinned in
`.python-version`; `uv` fetches it automatically if you don't have it).

### 1. Install uv (one-time)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# then restart your shell, or: source $HOME/.local/bin/env
```

### 2. Install the environment

From this directory (`tools/agent-upf-deployment/`):

```bash
uv sync
```

That single command:
- fetches Python 3.12 if it's not already installed,
- creates a local virtual environment in `.venv/`,
- installs the exact locked versions of all dependencies (runtime + dev).

To install runtime dependencies only (no Jupyter / dev tools):

```bash
uv sync --no-dev
```

### 3. Run things

Prefix commands with `uv run` — no manual venv activation needed:

