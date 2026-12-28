# 🍋 limon

**An AI assistant for your terminal.** Ask in natural language and Limon can inspect your project, edit files, run commands, and explain the results. It asks for approval before risky actions.

Supported providers are **OpenAI** · **Google Gemini** · **Anthropic Claude** · **Ollama (local)**.

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![License](https://img.shields.io/badge/license-GPL--3.0-blue)
![Platform](https://img.shields.io/badge/platform-linux%20%7C%20macOS%20%7C%20windows-lightgrey)
[![GitHub Release](https://img.shields.io/github/v/release/horoslinux/limon)](https://github.com/horoslinux/limon/releases)

![](docs/assets/screenshot.png)

## Features

- Explore a project and understand its structure.
- Search and edit code, run tests, and fix failures.
- Create and delete files with backups of modified files.
- Read web pages for current information.
- Run Git, build, and package installation commands.

## Installation

Python 3.9+ and Git are required.

**Windows (PowerShell)**

```powershell
irm https://horoslinux.github.io/limon/install.ps1 | iex
```

**Linux / macOS**

```bash
curl -fsSL https://horoslinux.github.io/limon/install.sh | bash
```

Open a new terminal after installation. The virtual environment lives in `~/.limon/venv`. The installer downloads the latest stable release to a temporary directory and removes it after installation. Keep the virtual environment in place.

<details>
<summary>Install a single provider</summary>

```bash
curl -fsSL https://horoslinux.github.io/limon/install.sh | bash -s -- --extras claude
```

```powershell
$env:LIMON_EXTRAS = "claude"; irm https://horoslinux.github.io/limon/install.ps1 | iex
```

Choose `claude`, `openai`, `gemini`, or `all`.
</details>

<details>
<summary>Install from a local checkout</summary>

```bash
git clone https://github.com/horoslinux/limon.git
cd limon
bash docs/install.sh
```

On Windows, run `powershell -ExecutionPolicy Bypass -File .\docs\install.ps1`.
Local source files are preserved.
</details>

### Updates

```bash
limon update --check
limon update
```

Updates use the latest stable GitHub Release and preserve the providers selected during a clean installation.

### Uninstall

```bash
bash ~/.limon/uninstall.sh
```

```powershell
& "$HOME\.limon\uninstall.ps1"
```

For a custom environment, pass `--venv-dir DIR` or `-VenvDir DIR`. The scripts preserve user settings. To remove configuration files, run `limon uninstall` before uninstalling the package.

## Getting started

```bash
limon config
```

The wizard asks for a provider, API key, and model. Get an API key from [OpenAI](https://platform.openai.com/api-keys), [Gemini](https://aistudio.google.com/apikey), or [Anthropic](https://console.anthropic.com/settings/keys).

| Provider | Default model | API key environment variable |
| --- | --- | --- |
| `openai` | `gpt-4.1` | `OPENAI_API_KEY` |
| `gemini` | `gemini-flash-latest` | `GEMINI_API_KEY` |
| `claude` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `ollama` | `llama3.1` | None |

Settings are stored in `~/.config/limon/config.json`. For Ollama, start `ollama serve` and pull a model that supports tools.

## Usage

```bash
limon
limon -p "Summarize the files in this directory"
```

In interactive mode, use `/config` for settings, `/model` to select a model, and `/reset` to clear the conversation. Exit with `exit` or Ctrl+D.

| Command | Description |
| --- | --- |
| `limon` | Start interactive mode |
| `limon -p "question"` | Run a single prompt |
| `limon config` | Configure the provider and model |
| `limon models` | List available models |
| `limon update` | Update to the latest release |
| `limon uninstall` | Remove Limon configuration |
| `limon --version` | Show the installed version |

## Approval and backups

Limon scores operations from 0 to 10 and requests approval when the score reaches the configured threshold, which defaults to 5. Modified or deleted files are backed up in `.limon_backups/`. The scoring rules are imperfect, so review proposed commands carefully. API keys are stored locally and sent to the selected provider.

## Project instructions

Place a `LIMON.md` file in your working directory or a parent directory to provide project instructions to the model.

```markdown
Run tests with pytest -q. Do not modify the legacy directory.
```

## Background agent (Linux)

The optional systemd user service reports system events and diagnostics.

```bash
limon daemon install
limon daemon status
limon events
limon approvals
limon diagnose --last 30m
limon daemon uninstall
```

The background service requires Linux with systemd. Other commands remain available on Windows and macOS.

## Troubleshooting

- If `limon` is missing, open a new terminal and check the installation directory and PATH.
- For API authentication errors, run `limon config` or set the provider's environment variable.
- For Windows character display issues, try Windows Terminal or `chcp 65001`.
- If the model list is unavailable, check the provider connection or enter a model name manually in `limon config`.

## Development

```bash
git clone https://github.com/horoslinux/limon.git
cd limon
pip install -e ".[dev]"
pytest
```

Core modules include `limon/tools.py`, `limon/danger.py`, and `limon/providers/`.
Contributions are welcome through pull requests and [Issues](https://github.com/horoslinux/limon/issues).

### Releases

Limon follows [SemVer](https://semver.org/). See [CHANGELOG.md](CHANGELOG.md) for release notes.
Update `limon/__init__.py` and the changelog, push the changes, then push a matching tag.

```bash
git tag -a v0.3.0 -m "Limon 0.3.0"
git push origin v0.3.0
```

GitHub Actions validates the tag, runs tests, builds packages, and publishes a [GitHub Release](https://github.com/horoslinux/limon/releases).

## License

[GPL-3.0](LICENSE)
