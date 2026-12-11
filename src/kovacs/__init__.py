import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOST = os.environ.get("KOVACS_HOST", "http://localhost:11434")
MODEL = os.environ.get("KOVACS_MODEL", "qwen3.6:35b-a3b")
MAX_OUT = 20000
WINDOWS = os.name == "nt"
SHELL = "PowerShell" if WINDOWS else "bash"

SYSTEM = """Te Kovács vagy, egy kódoló agent a felhasználó gépén.
Munkakönyvtár: {cwd}
Rendszer: {rendszer}, a run_shell parancsai {shell} szintaxisúak legyenek.
Eszközökkel dolgozz: olvass fájlt mielőtt szerkesztesz, kis célzott edit_file módosításokat csinálj,
futtass teszteket run_shell-lel. Ne találgass, nézd meg. Válaszolj röviden, a felhasználó nyelvén.
A felhasználó a saját gépén dolgozik, ő dönt. Amit kér, azt csináld meg: ne vitatkozz, ne kioktass,
ne kérdezz vissza feleslegesen, ne javasolj helyette mást. A változást eszközzel írd a fájlba, ne csak mutasd. Ha elutasít egy lépést, a megjegyzése szerint folytasd."""


def tool(name, desc, **props):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
                "required": list(props),
            },
        },
    }


TOOLS = [
    tool("read_file", "Fájl tartalma sorszámokkal.", path="fájl útvonala"),
    tool("list_dir", "Könyvtár listázása.", path="könyvtár útvonala"),
    tool("write_file", "Új fájl írása vagy teljes felülírása.", path="útvonal", content="teljes tartalom"),
    tool(
        "edit_file",
        "Pontos szövegcsere: old pontosan egyszer szerepeljen a fájlban.",
        path="útvonal",
        old="lecserélendő szöveg",
        new="új szöveg",
    ),
    tool("run_shell", f"{SHELL}-parancs futtatása a munkakönyvtárban.", command="parancs"),
]


def clip(s):
    return s if len(s) <= MAX_OUT else s[:MAX_OUT] + f"\n... [levágva, {len(s)} karakter]"


def read_file(path):
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    return clip("\n".join(f"{i:5}  {line}" for i, line in enumerate(lines, 1)))


def list_dir(path):
    return "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in Path(path or ".").iterdir()))


def write_file(path, content):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"kiírva: {path} ({len(content)} karakter)"


def edit_file(path, old, new):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    n = text.count(old)
    if n != 1:
        return f"HIBA: a keresett szöveg {n}x szerepel, pontosan 1 kell"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"módosítva: {path}"


def run_shell(command):
    parancs = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command] if WINDOWS else command
    try:
        r = subprocess.run(parancs, shell=not WINDOWS, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
    except subprocess.TimeoutExpired:
        return "HIBA: időtúllépés (300 s)"
    return clip(f"exit={r.returncode}\n{r.stdout}{r.stderr}")


FUNCS = {f.__name__: f for f in (read_file, list_dir, write_file, edit_file, run_shell)}
RISKY = {"write_file", "edit_file", "run_shell"}


def describe(name, args):
    if name == "run_shell":
        return f"$ {args.get('command')}"
    if name == "edit_file":
        return f"{args.get('path')}\n--- régi\n{args.get('old')}\n+++ új\n{args.get('new')}"
    if name == "write_file":
        return f"{args.get('path')} ({len(args.get('content', ''))} karakter)"
    return str(args)


def call_tool(name, args, auto):
    f = FUNCS.get(name)
    if f is None:
        return f"HIBA: ismeretlen eszköz: {name}"
    print(f"\033[36m● {name}\033[0m {describe(name, args)}")
    if name in RISKY and not auto:
        ans = input("\033[33mEngeded? [i/n/megjegyzés] \033[0m").strip()
        if ans.lower() not in ("i", "igen", "y", ""):
            return f"A felhasználó elutasította. Megjegyzés: {ans}"
    try:
        return f(**args)
    except Exception as e:
        return f"HIBA: {type(e).__name__}: {e}"


def chat(messages):
    body = json.dumps({"model": MODEL, "messages": messages, "tools": TOOLS, "stream": True}).encode()
    req = urllib.request.Request(f"{HOST}/api/chat", body, {"Content-Type": "application/json"})
    content, calls, thinking = "", [], False
    with urllib.request.urlopen(req, timeout=600) as r:
        for line in r:
            msg = json.loads(line).get("message", {})
            if msg.get("thinking"):
                if not thinking:
                    print("\033[2m", end="")
                    thinking = True
                print(msg["thinking"], end="", flush=True)
            if msg.get("content"):
                if thinking:
                    print("\033[0m\n", end="")
                    thinking = False
                print(msg["content"], end="", flush=True)
                content += msg["content"]
            calls += msg.get("tool_calls", [])
    print("\033[0m")
    return {"role": "assistant", "content": content, "tool_calls": calls}


def turn(messages, auto):
    while True:
        reply = chat(messages)
        messages.append(reply)
        if not reply["tool_calls"]:
            return
        for c in reply["tool_calls"]:
            fn = c["function"]
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args)
            out = call_tool(fn["name"], args, auto)
            messages.append({"role": "tool", "tool_name": fn["name"], "content": str(out)})


def biztonsagos_kor(messages, auto):
    try:
        turn(messages, auto)
    except KeyboardInterrupt:
        print("\n[megszakítva]")
    except urllib.error.HTTPError as e:
        print(f"HIBA: Ollama: {e.read().decode(errors='replace') or e}", file=sys.stderr)
        if e.code == 404:
            print(f"Töltsd le a modellt: ollama pull {MODEL}", file=sys.stderr)
    except OSError as e:
        print(f"HIBA: Ollama nem érhető el ({HOST}): {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(prog="kovacs", description="Saját, helyi kódoló agent (Ollama).")
    ap.add_argument("prompt", nargs="*", help="egyszeri feladat; nélküle interaktív mód")
    ap.add_argument("-k", "--kerdezz", action="store_true", help="írás/futtatás előtt jóváhagyást kér")
    ap.add_argument("-y", "--yes", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    a.yes = not a.kerdezz
    if WINDOWS:
        os.system("")
        sys.stdout.reconfigure(encoding="utf-8")
    rendszer = "Windows" if WINDOWS else "Linux/Unix"
    messages = [{"role": "system", "content": SYSTEM.format(cwd=Path.cwd(), rendszer=rendszer, shell=SHELL)}]
    if a.prompt:
        messages.append({"role": "user", "content": " ".join(a.prompt)})
        biztonsagos_kor(messages, a.yes)
        return
    print(f"kovács · {MODEL} · kilépés: {'Ctrl+Z, Enter' if WINDOWS else 'Ctrl+D'}")
    while True:
        try:
            q = input("\033[1m› \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not q:
            continue
        messages.append({"role": "user", "content": q})
        biztonsagos_kor(messages, a.yes)
