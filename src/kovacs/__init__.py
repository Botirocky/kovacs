# Kovács: helyi kódoló AI agent Ollamára, csak a Python standard könyvtárával.
# Funkciók: eszközhívás (fájl olvasás/írás/szerkesztés, shell), modellverseny,
# modellváltás menet közben, AutoTune mintavételezés, előzmények mentése.
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

# Az Ollama szerver címe és az alapmodell, környezeti változóval felülírható.
HOST = os.environ.get("KOVACS_HOST", "http://localhost:11434")
MODEL = os.environ.get("KOVACS_MODEL", "qwen3.6:35b-a3b")
# Egy eszköz kimenetéből legfeljebb ennyi karakter megy vissza a modellnek.
MAX_OUT = 20000
# Windowson PowerShell fut, máshol bash.
WINDOWS = os.name == "nt"
SHELL = "PowerShell" if WINDOWS else "bash"
# A versenyben legfeljebb ennyi modell indul egyszerre.
MAX_VERSENYZO = 5
# Az előzmények helye: Windowson %LOCALAPPDATA%\kovacs, máshol ~/.local/share/kovacs.
ADAT_MAPPA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "kovacs" / "elozmenyek"

# A rendszerprompt: a munkamód és a szabályok, amiket a modell mindig megkap.
SYSTEM = """Te Kovács vagy, egy kódoló agent a felhasználó gépén.
Munkakönyvtár: {cwd}
Rendszer: {rendszer}, a run_shell parancsai {shell} szintaxisúak legyenek.
Eszközökkel dolgozz: olvass fájlt mielőtt szerkesztesz, kis célzott edit_file módosításokat csinálj,
futtass teszteket run_shell-lel. Ne találgass, nézd meg. Válaszolj röviden, a felhasználó nyelvén.
A felhasználó a saját gépén dolgozik, ő dönt. Amit kér, azt csináld meg: ne vitatkozz, ne kioktass,
ne kérdezz vissza feleslegesen, ne javasolj helyette mást. A változást eszközzel írd a fájlba, ne csak mutasd.
Ha elutasít egy lépést, a megjegyzése szerint folytasd.

Szabályok:
- Csak a felhasználó saját gépén és saját projektjein dolgozol.
- Nem írsz kártevőt, nem segítesz más gépek, fiókok vagy adatok engedély nélküli elérésében.
- Nem gyűjtesz és nem küldesz ki jelszót, kulcsot vagy személyes adatot.
- Ha egy kérés ezekbe ütközik, egy mondatban mondd meg, és csináld meg azt a részét, ami belefér."""

# AutoTune: kulcsszavak alapján felismert feladattípusok és a hozzájuk illő mintavételezés.
# Sorrend számít: az első találat nyer. Az utolsó az alapértelmezett.
AUTOTUNE = [
    ("hibakeresés", ("hiba", "bug", "error", "exception", "traceback", "nem működik", "elszáll", "crash"),
     {"temperature": 0.1, "top_p": 0.8}),
    ("kód", ("írj", "írd", "függvény", "kód", "javítsd", "refaktor", "teszt", "implement", "fix", "code"),
     {"temperature": 0.2, "top_p": 0.9}),
    ("magyarázat", ("mi az", "miért", "hogyan", "magyarázd", "explain", "mit csinál"),
     {"temperature": 0.5, "top_p": 0.9}),
    ("ötletelés", ("ötlet", "javasolj", "találj ki", "brainstorm", "név", "nevet"),
     {"temperature": 0.9, "top_p": 0.95}),
    ("általános", (), {"temperature": 0.4, "top_p": 0.9}),
]


def tool(name, desc, **props):
    # Egy eszköz leírása az Ollama tool-hívás formátumában; minden paraméter szöveg és kötelező.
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


# Az eszközök, amiket a modell hívhat.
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
    # Túl hosszú kimenet levágása, hogy ne teljen meg a modell kontextusa.
    return s if len(s) <= MAX_OUT else s[:MAX_OUT] + f"\n... [levágva, {len(s)} karakter]"


def read_file(path):
    # Fájl olvasása sorszámokkal, hogy a modell pontosan hivatkozhasson a sorokra.
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    return clip("\n".join(f"{i:5}  {line}" for i, line in enumerate(lines, 1)))


def list_dir(path):
    # Könyvtár tartalma ábécérendben, a mappák végén perjellel.
    return "\n".join(sorted(p.name + ("/" if p.is_dir() else "") for p in Path(path or ".").iterdir()))


def write_file(path, content):
    # Fájl írása; a hiányzó szülőmappákat létrehozza.
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return f"kiírva: {path} ({len(content)} karakter)"


def edit_file(path, old, new):
    # Pontos szövegcsere: csak akkor módosít, ha a régi szöveg pontosan egyszer szerepel.
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    n = text.count(old)
    if n != 1:
        return f"HIBA: a keresett szöveg {n}x szerepel, pontosan 1 kell"
    p.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"módosítva: {path}"


def run_shell(command):
    # Parancs futtatása: Windowson PowerShellben, máshol a rendszer shelljében; 300 s időkorlát.
    parancs = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command] if WINDOWS else command
    try:
        r = subprocess.run(parancs, shell=not WINDOWS, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
    except subprocess.TimeoutExpired:
        return "HIBA: időtúllépés (300 s)"
    return clip(f"exit={r.returncode}\n{r.stdout}{r.stderr}")


# Név szerint hívható eszközök, és azok, amelyek módosítanak (ezekhez kérhető jóváhagyás).
FUNCS = {f.__name__: f for f in (read_file, list_dir, write_file, edit_file, run_shell)}
RISKY = {"write_file", "edit_file", "run_shell"}


def describe(name, args):
    # Egy eszközhívás rövid, ember által olvasható leírása a képernyőre.
    if name == "run_shell":
        return f"$ {args.get('command')}"
    if name == "edit_file":
        return f"{args.get('path')}\n--- régi\n{args.get('old')}\n+++ új\n{args.get('new')}"
    if name == "write_file":
        return f"{args.get('path')} ({len(args.get('content', ''))} karakter)"
    return str(args)


def call_tool(name, args, auto):
    # Egy eszköz végrehajtása; ha nem auto módban vagyunk, a módosító lépés előtt rákérdez.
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


def autotune(szoveg):
    # A felhasználó utolsó üzenetéből kitalálja a feladat típusát, és visszaadja a hozzá illő beállítást.
    kicsi = szoveg.lower()
    for nev, szavak, opciok in AUTOTUNE:
        if any(sz in kicsi for sz in szavak):
            return nev, opciok
    return AUTOTUNE[-1][0], AUTOTUNE[-1][2]


def modellek():
    # A telepített Ollama-modellek nevei (GET /api/tags).
    with urllib.request.urlopen(f"{HOST}/api/tags", timeout=10) as r:
        return sorted(m["name"] for m in json.load(r).get("models", []))


def chat(messages, model, opciok=None, stream=True):
    # Egy kérés az Ollamának. Streamelve azonnal kiírja a gondolkodást és a választ;
    # stream nélkül (verseny) csendben gyűjti, és a válasz mellé az eltelt időt is visszaadja.
    body = {"model": model, "messages": messages, "tools": TOOLS, "stream": stream}
    if opciok:
        body["options"] = opciok
    req = urllib.request.Request(f"{HOST}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    content, calls, thinking = "", [], False
    kezdet = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as r:
        if not stream:
            msg = json.load(r).get("message", {})
            return {"role": "assistant", "content": msg.get("content", ""),
                    "tool_calls": msg.get("tool_calls", [])}, time.monotonic() - kezdet
        for line in r:
            msg = json.loads(line).get("message", {})
            # A gondolkodás halványan jelenik meg, a válasz normál színnel.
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
    return {"role": "assistant", "content": content, "tool_calls": calls}, time.monotonic() - kezdet


def pontoz(valasz, ido):
    # A versenyben egy válasz pontszáma: használható eszközhívás, érdemi tartalom és gyorsaság.
    # Üres válasz 0 pontot kap; a hossz csak egy határig számít, hogy a szószaporítás ne nyerjen.
    pont = 0.0
    for c in valasz["tool_calls"]:
        if c.get("function", {}).get("name") in FUNCS:
            pont += 3
    tartalom = valasz["content"].strip()
    if tartalom:
        pont += 1 + min(len(tartalom), 1500) / 1500
    if pont == 0:
        return 0.0
    return round(pont + max(0.0, 1 - ido / 120), 3)


def verseny(messages, versenyzok, opciok):
    # Ugyanazt a kérést több modell kapja meg párhuzamosan; a legtöbb pontot kapott válasz nyer.
    # A hibás vagy elérhetetlen modell kiesik, a többi folytatja.
    def egy(model):
        try:
            valasz, ido = chat(messages, model, opciok, stream=False)
            return model, valasz, ido, pontoz(valasz, ido)
        except (OSError, ValueError):
            return model, None, 0.0, -1.0

    with ThreadPoolExecutor(max_workers=len(versenyzok)) as pool:
        eredmenyek = list(pool.map(egy, versenyzok))
    # Eredménytábla a képernyőre, pontszám szerint csökkenő sorrendben.
    eredmenyek.sort(key=lambda e: e[3], reverse=True)
    for model, valasz, ido, pont in eredmenyek:
        allapot = "hiba" if valasz is None else f"{pont:5.2f} pont, {ido:5.1f} s"
        print(f"\033[2m  {model:30} {allapot}\033[0m")
    model, valasz, _ido, pont = eredmenyek[0]
    if valasz is None:
        raise OSError("egyik versenyző modell sem válaszolt")
    print(f"\033[32m🏆 {model}\033[0m")
    if valasz["content"]:
        print(valasz["content"])
    return valasz


class Munkamenet:
    # Egy beszélgetés állapota: üzenetek, aktuális modell, verseny- és AutoTune-beállítás, mentési fájl.
    def __init__(self, auto, model=MODEL, versenyzok=None, autotune_be=True, fajl=None):
        self.auto = auto
        self.model = model
        self.versenyzok = versenyzok or []
        self.autotune_be = autotune_be
        rendszer = "Windows" if WINDOWS else "Linux/Unix"
        self.messages = [{"role": "system", "content": SYSTEM.format(cwd=Path.cwd(), rendszer=rendszer, shell=SHELL)}]
        self.fajl = fajl or ADAT_MAPPA / f"{datetime.now():%Y%m%d-%H%M%S}.json"

    def ment(self):
        # Az előzmények JSON-ba írása minden kör után; ideiglenes fájlon át, hogy ne sérüljön.
        self.fajl.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.fajl.with_suffix(".tmp")
        tmp.write_text(json.dumps({"model": self.model, "messages": self.messages}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(self.fajl)

    @classmethod
    def utolso(cls, auto):
        # A legutóbb mentett beszélgetés visszatöltése; ha nincs, üres munkamenet indul.
        fajlok = sorted(ADAT_MAPPA.glob("*.json")) if ADAT_MAPPA.exists() else []
        m = cls(auto)
        if fajlok:
            adat = json.loads(fajlok[-1].read_text(encoding="utf-8"))
            m.messages, m.model, m.fajl = adat["messages"], adat.get("model", MODEL), fajlok[-1]
            print(f"\033[2mfolytatás: {fajlok[-1].name} ({len(m.messages) - 1} üzenet)\033[0m")
        return m

    def opciok(self):
        # Az AutoTune beállítása az utolsó felhasználói üzenet alapján (ha be van kapcsolva).
        if not self.autotune_be:
            return None
        utolso = next((m["content"] for m in reversed(self.messages) if m["role"] == "user"), "")
        nev, opciok = autotune(utolso)
        print(f"\033[2mAutoTune: {nev} (temperature {opciok['temperature']})\033[0m")
        return opciok

    def kor(self):
        # Egy teljes kör: a modell válaszol, az eszközhívásait végrehajtjuk, amíg már nem hív eszközt.
        opciok = self.opciok()
        while True:
            if len(self.versenyzok) > 1:
                reply = verseny(self.messages, self.versenyzok, opciok)
            else:
                reply, _ido = chat(self.messages, self.model, opciok)
            self.messages.append(reply)
            if not reply["tool_calls"]:
                return
            for c in reply["tool_calls"]:
                fn = c["function"]
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    args = json.loads(args)
                out = call_tool(fn["name"], args, self.auto)
                self.messages.append({"role": "tool", "tool_name": fn["name"], "content": str(out)})

    def biztonsagos_kor(self):
        # Egy kör hibakezeléssel: Ctrl+C megszakít, az Ollama-hibák érthető üzenetet adnak; a végén ment.
        try:
            self.kor()
        except KeyboardInterrupt:
            print("\n[megszakítva]")
        except urllib.error.HTTPError as e:
            print(f"HIBA: Ollama: {e.read().decode(errors='replace') or e}", file=sys.stderr)
            if e.code == 404:
                print(f"Töltsd le a modellt: ollama pull {self.model}", file=sys.stderr)
        except OSError as e:
            print(f"HIBA: Ollama nem érhető el ({HOST}): {e}", file=sys.stderr)
        self.ment()

    def parancs(self, sor):
        # A perjellel kezdődő belső parancsok kezelése. Igazat ad, ha a sor parancs volt.
        if not sor.startswith("/"):
            return False
        nev, _, ertek = sor[1:].partition(" ")
        ertek = ertek.strip()
        try:
            if nev == "modell" and ertek:
                # Modellváltás menet közben; a beszélgetés megmarad.
                self.model = ertek
                self.versenyzok = []
                print(f"modell: {self.model}")
            elif nev in ("modell", "modellek"):
                # A telepített modellek listája, csillag jelöli az aktuálisat.
                for m in modellek():
                    print(("* " if m == self.model else "  ") + m)
            elif nev == "verseny":
                # /verseny a,b,c: ezek versenyeznek; /verseny ki: vissza egy modellre.
                if ertek in ("", "ki"):
                    self.versenyzok = []
                    print(f"verseny ki, modell: {self.model}")
                else:
                    self.versenyzok = [m.strip() for m in ertek.split(",") if m.strip()][:MAX_VERSENYZO]
                    print("versenyzők: " + ", ".join(self.versenyzok))
            elif nev == "autotune":
                # /autotune be|ki
                self.autotune_be = ertek != "ki"
                print("AutoTune " + ("be" if self.autotune_be else "ki"))
            elif nev == "uj":
                # Új beszélgetés új mentési fájlba; a régi megmarad.
                uj = Munkamenet(self.auto, self.model, self.versenyzok, self.autotune_be)
                self.messages, self.fajl = uj.messages, uj.fajl
                print("új beszélgetés")
            else:
                print("parancsok: /modell [név], /modellek, /verseny a,b,c | ki, /autotune be|ki, /uj")
        except OSError as e:
            print(f"HIBA: {e}", file=sys.stderr)
        return True


def main():
    # Parancssori belépési pont: egyszeri feladat vagy interaktív mód.
    ap = argparse.ArgumentParser(prog="kovacs", description="Saját, helyi kódoló agent (Ollama).")
    ap.add_argument("prompt", nargs="*", help="egyszeri feladat; nélküle interaktív mód")
    ap.add_argument("-k", "--kerdezz", action="store_true", help="írás/futtatás előtt jóváhagyást kér")
    ap.add_argument("-y", "--yes", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("-m", "--modell", help="modell erre a futásra (alap: KOVACS_MODEL)")
    ap.add_argument("-v", "--verseny", help="vesszővel elválasztott modellek, amelyek versenyeznek")
    ap.add_argument("-f", "--folytat", action="store_true", help="a legutóbbi beszélgetés folytatása")
    ap.add_argument("--autotune-ki", action="store_true", help="AutoTune kikapcsolása")
    a = ap.parse_args()
    # Windowson bekapcsoljuk az ANSI-színeket és az UTF-8 kimenetet.
    if WINDOWS:
        os.system("")
        sys.stdout.reconfigure(encoding="utf-8")
    auto = not a.kerdezz
    m = Munkamenet.utolso(auto) if a.folytat else Munkamenet(auto)
    if a.modell:
        m.model = a.modell
    if a.verseny:
        m.parancs(f"/verseny {a.verseny}")
    m.autotune_be = not a.autotune_ki
    if a.prompt:
        m.messages.append({"role": "user", "content": " ".join(a.prompt)})
        m.biztonsagos_kor()
        return
    kilepes = "Ctrl+Z, Enter" if WINDOWS else "Ctrl+D"
    print(f"kovács · {m.model} · /súgó: parancsok · kilépés: {kilepes}")
    while True:
        try:
            q = input("\033[1m› \033[0m").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not q or m.parancs(q):
            continue
        m.messages.append({"role": "user", "content": q})
        m.biztonsagos_kor()
