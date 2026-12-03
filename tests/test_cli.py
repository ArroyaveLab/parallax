import json

from parallax.cli import main


def reader(path, vals):
    path.write_text("\n".join(json.dumps({"row": i, "location": f"p.{p}, Table 1", "phases": ["La2TiO5"],
                                          "value_printed": v}) for i, (p, v) in enumerate(vals, 1)) + "\n",
                    encoding="utf-8")


def test_one_paper_from_listing_to_conclusion(tmp_path, capsys):
    run = lambda *a: main(["--project", str(tmp_path), *a])  # noqa: E731
    reader(tmp_path / "A.jsonl", [("3", "44.2"), ("3", "1.0")])
    reader(tmp_path / "B.jsonl", [("3", "44.2"), ("4", "2.0")])
    assert run("list", "P1") == 0
    for r in "AB":
        assert run("packed", "P1", "--reader", r, "--prompt-version", "v1") == 0
    assert run("compare", "P1", "--a", str(tmp_path / "A.jsonl"), "--b", str(tmp_path / "B.jsonl")) == 2
    assert not (tmp_path / "readings").exists()  # a refused comparison writes nothing
    for r in "AB":
        assert run("returned", "P1", "--reader", r, "--status", "done") == 0
        assert run("checked", "P1", "--reader", r, "--errors", "0") == 0
    assert run("compare", "P1", "--a", str(tmp_path / "A.jsonl"), "--b", str(tmp_path / "B.jsonl")) == 0
    capsys.readouterr()
    assert run("items", "P1") == 0
    listed = capsys.readouterr().out.split()
    assert "P1-001" in listed and "P1-003" in listed
    assert run("file", "P1", "--output", "o.jsonl", "--by", "Opus") == 2
    assert run("settle", "P1-001", "--verdict", "A", "--cause", "reader_slip", "--basis", "p.3", "--by", "Opus") == 0
    assert run("settle", "P1-003", "--verdict", "both", "--cause", "rule_unclear", "--basis", "p.4",
               "--by", "Opus") == 0
    assert run("file", "P1", "--output", "o.jsonl", "--by", "Opus") == 0
    capsys.readouterr()
    run("status")
    assert "P1       learning" in capsys.readouterr().out
    assert run("rule", "P1-003", "--declined", "one-off layout", "--by", "Opus") == 0
    capsys.readouterr()
    run("status")
    assert capsys.readouterr().out.startswith("1 papers: 1 concluded, 0 dropped, 0 open")
