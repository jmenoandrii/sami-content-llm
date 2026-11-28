import json
from pathlib import Path

from typer.testing import CliRunner

from samicontent import cli

FIX = Path(__file__).parent.parent / "fixtures" / "reference"
PRODUCTS = [(10, "Прямий диван ТЕСТО із однією боковиною, букле"), (11, "Прямий диван ТЕСТО із двома боковинами, букле"),
            (20, "Офісний стілець КЕТ, тканина"), (21, "Офісний стілець ПРИЗМА з підлокітниками, рогошка"),
            (40, "Напівбарний стілець MARK, велюр"), (41, "Напівбарний стілець MARK, рогошка")]


def test_reference_command_writes_jsonl_and_reports_unmatched(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "load_product_names", lambda dsn: PRODUCTS)
    out = tmp_path / "reference.jsonl"
    manual = tmp_path / "manual.yaml"
    manual.write_text('"Офісний стілець КЕТ": 20\n', encoding="utf-8")
    result = CliRunner().invoke(cli.app, ["dataset", "reference", "--dir", str(FIX), "--dsn", "mysql://u:p@h/db",
                                          "--manual", str(manual), "--out", str(out)])
    assert result.exit_code == 0, result.output
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 6 and all(r["id_product"] for r in rows)
    assert {r["id_product"] for r in rows} == {10, 11, 20, 21, 40, 41}
    assert "6/6" in result.stdout
