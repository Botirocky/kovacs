# kovács

Saját, nyílt forrású kódoló AI agent. Helyben fut, a modell az Ollamán (alap: `qwen3.6:35b-a3b`).
Függőség nincs, csak Python standard könyvtár.

## Eszközök

`read_file`, `list_dir`, `write_file`, `edit_file` (pontos szövegcsere), `run_bash`.
Írás és parancsfuttatás előtt rákérdez (`i` = igen, bármi más = elutasítás, a szöveg megjegyzésként visszamegy a modellnek).

## Használat

```sh
uv tool install -e .
kovacs                          # interaktív
kovacs "javítsd a hibás tesztet" # egyszeri feladat
kovacs -y "..."                 # jóváhagyás nélkül
```

Környezeti változók: `KOVACS_MODEL`, `KOVACS_HOST` (alap: `http://localhost:11434`).

## Teszt

```sh
uv run pytest
```
