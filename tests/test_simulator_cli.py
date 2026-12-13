import json

import pytest

from ground import simulator


def test_cli_prints_valid_json_to_stdout(capsys):
    exit_code = simulator.main([])

    captured = capsys.readouterr()
    result = json.loads(captured.out)[0]

    assert exit_code == 0
    assert captured.err == ""
    assert set(result) == {
        "baseline",
        "candidate",
        "relative_bmr_reduction",
    }
    assert result["baseline"]["regret_count"] is None


def test_cli_saves_and_prints_json(tmp_path, capsys):
    output_path = tmp_path / "results.json"

    exit_code = simulator.main(["--output", str(output_path)])

    captured = capsys.readouterr()
    stdout_result = json.loads(captured.out)
    file_result = json.loads(output_path.read_text(encoding="utf-8"))

    assert exit_code == 0
    assert captured.err == ""
    assert file_result == stdout_result


def test_cli_passes_all_config_paths_to_simulator(monkeypatch, capsys):
    config_paths = {
        "ground_config_path": "ground-test.yaml",
        "diagnostics_config_path": "diagnostics-test.yaml",
        "candidate_config_path": "candidate-test.yaml",
    }
    calls = []

    def fake_simulate(**kwargs):
        calls.append(kwargs)
        return [{"ok": True}]

    monkeypatch.setattr(simulator, "simulate", fake_simulate)

    exit_code = simulator.main([
        "--ground-config", config_paths["ground_config_path"],
        "--diagnostics-config", config_paths["diagnostics_config_path"],
        "--candidate-config", config_paths["candidate_config_path"],
    ])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert json.loads(captured.out) == [{"ok": True}]
    assert calls == [config_paths]


def test_cli_help_lists_options(capsys):
    with pytest.raises(SystemExit) as exc_info:
        simulator.main(["--help"])

    captured = capsys.readouterr()
    assert exc_info.value.code == 0
    assert "--ground-config" in captured.out
    assert "--diagnostics-config" in captured.out
    assert "--candidate-config" in captured.out
    assert "--output" in captured.out
    assert "configs/ground.yaml" in captured.out


def test_cli_reports_configuration_error_to_stderr(tmp_path, capsys):
    missing_config = tmp_path / "missing.yaml"

    exit_code = simulator.main([
        "--ground-config", str(missing_config)
    ])

    captured = capsys.readouterr()
    assert exit_code != 0
    assert captured.out == ""
    assert "error:" in captured.err
    assert str(missing_config) in captured.err


def test_cli_reports_output_error_to_stderr(tmp_path, capsys):
    output_path = tmp_path / "missing-directory" / "results.json"

    exit_code = simulator.main(["--output", str(output_path)])

    captured = capsys.readouterr()
    assert exit_code != 0
    assert captured.out == ""
    assert "error:" in captured.err


@pytest.mark.parametrize("output_path", ["", "   "])
def test_cli_rejects_empty_output_path(output_path, capsys):
    exit_code = simulator.main(["--output", output_path])

    captured = capsys.readouterr()
    assert exit_code != 0
    assert captured.out == ""
    assert "--output must be a non-empty path" in captured.err
