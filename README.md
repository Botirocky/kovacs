# kovács

My own open-source coding AI agent. It runs locally with a model on Ollama (default: `qwen3.6:35b-a3b`). No dependencies, only the Python standard library.

## Tools

`read_file`, `list_dir`, `write_file`, `edit_file` (exact text replacement), `run_bash`.

Before it writes a file or runs a command it asks for approval: `i` = yes, anything else = no, and your text goes back to the model as a comment.

## Usage

```sh
uv tool install -e .
kovacs                           # interactive
kovacs "fix the failing test"    # one-off task
kovacs -y "..."                  # no approval prompts
```

Environment variables: `KOVACS_MODEL`, `KOVACS_HOST` (default: `http://localhost:11434`).

## Tests

```sh
uv run pytest
```

## License

MIT, see [LICENSE](LICENSE).
