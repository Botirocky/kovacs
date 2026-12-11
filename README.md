# kovács

My own open-source coding AI agent. It runs locally with a model on Ollama (default: `qwen3.6:35b-a3b`). No dependencies, only the Python standard library.

## Tools

`read_file`, `list_dir`, `write_file`, `edit_file` (exact text replacement), `run_shell` (bash on Linux, PowerShell on Windows).

By default it writes files and runs commands without asking. With `-k` / `--kerdezz` it asks first: `i` = yes, anything else = no, and your text goes back to the model as a comment.

## Install on Windows 11

Download [`telepito.bat`](https://raw.githubusercontent.com/Botirocky/kovacs/main/telepito.bat) and double-click it. Or paste this into PowerShell:

```powershell
irm https://raw.githubusercontent.com/Botirocky/kovacs/main/telepito.ps1 | iex
```

It installs Ollama, uv and Kovács, picks a model that fits your RAM (32 GB+: `qwen3.6:35b-a3b`, 16 GB+: `qwen3:8b`, less: `qwen3:4b`), downloads it, and puts a Kovács icon on the desktop.

## Usage

```sh
uv tool install -e .
kovacs                           # interactive
kovacs "fix the failing test"    # one-off task
kovacs -k "..."                  # ask before writing/running
```

Environment variables: `KOVACS_MODEL`, `KOVACS_HOST` (default: `http://localhost:11434`).

## Features

- **Model race**: `kovacs -v qwen3.6:35b-a3b,qwen3:8b "..."` sends the same request to up to 5 models in parallel. Each answer is scored (usable tool calls, real content, speed) and the winner is used. Models that fail or cannot call tools drop out.
- **Switch models on the fly**: `/modell qwen3:8b`, `/modellek` lists the installed ones.
- **AutoTune**: picks temperature/top_p from the task type (debugging 0.1, code 0.2, explaining 0.5, brainstorming 0.9). `/autotune ki` or `--autotune-ki` turns it off.
- **History**: every conversation is saved (`~/.local/share/kovacs/elozmenyek`, on Windows `%LOCALAPPDATA%\kovacs\elozmenyek`). `kovacs -f` continues the last one, `/uj` starts a new one.
- **Rules**: it works only on your own machine and projects, writes no malware, does not access other people's machines or accounts, and does not send out passwords or keys.

In-chat commands: `/modell [name]`, `/modellek`, `/verseny a,b,c | ki`, `/autotune be|ki`, `/uj`.

## Tests

```sh
uv run pytest
```

## License

MIT, see [LICENSE](LICENSE).
