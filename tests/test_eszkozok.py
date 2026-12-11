# A Kovács eszközeinek és segédfüggvényeinek tesztjei (Ollama nélkül futnak).
import kovacs
from kovacs import Munkamenet, autotune, edit_file, pontoz, read_file, run_shell, write_file


def test_edit_csak_egyedi(tmp_path):
    # Ha a régi szöveg többször szerepel, nem módosít; egyedi találatnál cserél.
    f = tmp_path / "a.py"
    write_file(str(f), "x = 1\nx = 1\n")
    assert "2x" in edit_file(str(f), "x = 1", "x = 2")
    edit_file(str(f), "x = 1\nx = 1", "y = 3")
    assert "y = 3" in read_file(str(f))


def test_shell_kimenet_utf8(tmp_path, monkeypatch):
    # A shell kimenete ékezetekkel együtt, hibátlanul jön vissza.
    monkeypatch.chdir(tmp_path)
    out = run_shell("echo árvíztűrő")
    assert out.startswith("exit=0") and "árvíztűrő" in out


def test_autotune_feladattipus():
    # Hibakeresésnél alacsony, ötletelésnél magas temperature; ismeretlennél az alapérték.
    assert autotune("Traceback: KeyError a main.py-ban")[0] == "hibakeresés"
    assert autotune("javasolj nevet a projektnek")[1]["temperature"] == 0.9
    assert autotune("szia")[0] == "általános"


def test_pontoz_eszkozhivas_er_tobbet_ures_nulla():
    # A használható eszközhívás többet ér a puszta szövegnél, az üres válasz 0 pont.
    hivas = {"content": "", "tool_calls": [{"function": {"name": "read_file"}}]}
    szoveg = {"content": "kész", "tool_calls": []}
    ures = {"content": "  ", "tool_calls": []}
    assert pontoz(hivas, 5) > pontoz(szoveg, 5) > 0
    assert pontoz(ures, 1) == 0


def test_elozmenyek_mentese_es_folytatasa(tmp_path, monkeypatch):
    # A mentett beszélgetést a --folytat ugyanabból a fájlból tölti vissza, a modellel együtt.
    monkeypatch.setattr(kovacs, "ADAT_MAPPA", tmp_path)
    m = Munkamenet(True, model="proba:1b", fajl=tmp_path / "20260101-000000.json")
    m.messages.append({"role": "user", "content": "szia"})
    m.ment()
    v = Munkamenet.utolso(True)
    assert v.model == "proba:1b" and v.messages[-1]["content"] == "szia" and v.fajl == m.fajl


def test_parancsok_modell_es_verseny():
    # A /modell vált, a /verseny listát állít be, a /verseny ki visszaáll egy modellre.
    m = Munkamenet(True)
    assert m.parancs("/modell qwen3:8b") and m.model == "qwen3:8b"
    m.parancs("/verseny a, b ,c")
    assert m.versenyzok == ["a", "b", "c"]
    m.parancs("/verseny ki")
    assert m.versenyzok == []
    assert not m.parancs("sima kérdés")
