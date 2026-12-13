from pathlib import Path

import pytest
import yaml

from ground.simulator import load_configurations


def _write_configs(
    tmp_path,
    *,
    cache_size=1000,
    trace_files=None,
    window_size=2,
    regret_window=2,
    size_thresholds=None,
):
    sample_trace = tmp_path / "sample.csv"
    sample_trace.write_text("1,1,1\n", encoding="utf-8")

    ground = {
        "cache_size_bytes": cache_size,
        "trace_files": (
            [str(sample_trace)] if trace_files is None else trace_files
        ),
    }
    diagnostics = {
        "window_size": window_size,
        "regret_window": regret_window,
        "size_thresholds": (
            {"small": 400, "medium": 600}
            if size_thresholds is None
            else size_thresholds
        ),
    }
    candidate = {
        "parameters": {
            "probation_ratio": 0.20,
            "admission_ratio": 1.0,
        }
    }
    paths = []
    for name, contents in (
        ("ground.yaml", ground),
        ("diagnostics.yaml", diagnostics),
        ("candidate.yaml", candidate),
    ):
        path = tmp_path / name
        path.write_text(yaml.safe_dump(contents), encoding="utf-8")
        paths.append(path)

    return load_configurations(*paths)


def test_config():
    config = load_configurations()

    assert config["cache_size_bytes"] == 1000

    assert config["trace_files"] == [
        "data/sample_trace.csv"
    ]

    assert config["diagnostics"]["window_size"] == 2
    assert config["diagnostics"]["regret_window"] == 2

    assert config["diagnostics"]["size_thresholds"]["small"] == 400
    assert config["diagnostics"]["size_thresholds"]["medium"] == 600
    assert config["candidate_parameters"] == {
        "probation_ratio": 0.20,
        "admission_ratio": 1.0,
    }

    for trace in config["trace_files"]:
        assert Path(trace).is_file()


@pytest.mark.parametrize(
    "candidate_yaml, expected",
    [
        ("parameters: {}\n", {}),
        (
            "parameters:\n  future_parameter:\n    nested: [1, 2]\n",
            {"future_parameter": {"nested": [1, 2]}},
        ),
    ],
)
def test_ground_passes_candidate_parameters_unchanged(
    tmp_path, candidate_yaml, expected
):
    candidate_config = tmp_path / "candidate.yaml"
    candidate_config.write_text(candidate_yaml, encoding="utf-8")

    config = load_configurations(
        candidate_config_path=candidate_config
    )

    assert config["candidate_parameters"] == expected


@pytest.mark.parametrize(
    "cache_size",
    [0, -1, True, 1.5, float("nan"), float("inf"), "1000", None],
)
def test_config_rejects_invalid_cache_capacity(tmp_path, cache_size):
    with pytest.raises(
        ValueError, match="cache_size_bytes must be a positive integer"
    ):
        _write_configs(tmp_path, cache_size=cache_size)


@pytest.mark.parametrize("setting", ["window_size", "regret_window"])
@pytest.mark.parametrize(
    "value", [0, -1, True, 1.5, float("nan"), float("inf"), "2", None]
)
def test_config_rejects_invalid_windows(tmp_path, setting, value):
    options = {setting: value}
    with pytest.raises(
        ValueError, match=f"{setting} must be a positive integer"
    ):
        _write_configs(tmp_path, **options)


def test_config_rejects_empty_trace_list(tmp_path):
    with pytest.raises(ValueError, match="trace_files must be a non-empty list"):
        _write_configs(tmp_path, trace_files=[])


@pytest.mark.parametrize(
    "trace_factory, error",
    [
        (lambda _tmp: [""], "non-empty path string"),
        (lambda _tmp: ["   "], "non-empty path string"),
        (lambda _tmp: [None], "non-empty path string"),
        (lambda tmp: [str(tmp / "missing.csv")], "existing file"),
        (lambda tmp: [str(tmp)], "existing file"),
        (lambda _tmp: ["bad\0path"], "existing file"),
    ],
)
def test_config_rejects_invalid_trace_paths(tmp_path, trace_factory, error):
    with pytest.raises(ValueError, match=error):
        _write_configs(
            tmp_path, trace_files=trace_factory(tmp_path)
        )


@pytest.mark.parametrize(
    "thresholds",
    [
        {"small": 0, "medium": 600},
        {"small": -1, "medium": 600},
        {"small": 400, "medium": 400},
        {"small": 600, "medium": 400},
        {"small": 400.5, "medium": 600},
        {"small": 400, "medium": 600.5},
        {"small": True, "medium": 600},
        {"small": 400, "medium": False},
        {"small": 400, "medium": float("nan")},
        {"small": 400, "medium": float("inf")},
        {"medium": 600},
    ],
)
def test_config_rejects_invalid_size_thresholds(tmp_path, thresholds):
    with pytest.raises(ValueError, match="size_thresholds"):
        _write_configs(tmp_path, size_thresholds=thresholds)


def test_config_rejects_non_mapping_size_thresholds(tmp_path):
    with pytest.raises(ValueError, match="size_thresholds must be a mapping"):
        _write_configs(tmp_path, size_thresholds=[])
