import yaml
import json
from pathlib import Path


def load_config(path):
    with open(path, "r") as file:
        return yaml.safe_load(file)


def main():
    config = load_config("experiments/config.yaml")

    print(json.dumps(config, indent=4))

    # Verify configuration values.
    assert config["cache_size_bytes"] == 1000

    assert config["trace_files"] == [
        "experiments/sample_trace.csv"
    ]

    assert config["diagnostics"]["window_size"] == 2
    assert config["diagnostics"]["regret_window"] == 2

    assert config["diagnostics"]["size_thresholds"]["small"] == 400
    assert config["diagnostics"]["size_thresholds"]["medium"] == 600

    # Verify that the required files exist.
    for trace in config["trace_files"]:
        assert Path(trace).is_file()

    assert Path(config["policy"]).is_file()

    print("\nPASS: Configuration loaded successfully.")


if __name__ == "__main__":
    main()
