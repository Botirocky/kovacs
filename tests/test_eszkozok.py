from kovacs import edit_file, read_file, write_file


def test_edit_csak_egyedi(tmp_path):
    f = tmp_path / "a.py"
    write_file(str(f), "x = 1\nx = 1\n")
    assert "2x" in edit_file(str(f), "x = 1", "x = 2")
    edit_file(str(f), "x = 1\nx = 1", "y = 3")
    assert "y = 3" in read_file(str(f))
