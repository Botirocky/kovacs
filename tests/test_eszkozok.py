from kovacs import edit_file, read_file, run_shell, write_file


def test_edit_csak_egyedi(tmp_path):
    f = tmp_path / "a.py"
    write_file(str(f), "x = 1\nx = 1\n")
    assert "2x" in edit_file(str(f), "x = 1", "x = 2")
    edit_file(str(f), "x = 1\nx = 1", "y = 3")
    assert "y = 3" in read_file(str(f))


def test_shell_kimenet_utf8(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run_shell("echo árvíztűrő")
    assert out.startswith("exit=0") and "árvíztűrő" in out
