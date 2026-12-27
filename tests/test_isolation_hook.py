"""Checks on the protection hooks and on the settings of start-cache-helper.sh.

These tests show what the hooks decide and which sandbox settings are written.
They do NOT show that Copilot's sandbox enforces those settings: only a canary
check in a real sandboxed session can. All files here are synthetic.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REAL = Path(__file__).resolve().parents[1]
EVALUATE = "uv run --locked python src/ground/evaluate.py --hypothesis"


@pytest.fixture
def project(tmp_path):
    """A project with the real hooks and synthetic files."""
    root = tmp_path.resolve() / "project"
    shutil.copytree(REAL / ".github/hooks", root / ".github/hooks")
    shutil.copy(REAL / "start-cache-helper.sh", root)
    for name in (
        "data/train/a.csv", "data/validation/v.csv", "data/test/t.csv",
        "data/README.md", "runs/log.jsonl", "runs/eval-01.json",
        "runs/benchmarks.jsonl", "runs/grid_search/log.jsonl",
        "src/ground/evaluate.py", "src/ground/simulator.py",
        "src/policies/candidate.py", "experiments/grid_search.py",
        "configs/ground.yaml", "configs/candidate.yaml",
        "configs/diagnostics.yaml", "docs/spec.md", "tests/test_x.py",
    ):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("synthetic\n")
    return root


def is_denied(project, tool, args):
    """Ask every hook whose matcher fits the tool, as Copilot does."""
    for config in sorted((project / ".github/hooks").glob("*.json")):
        for hook in json.loads(config.read_text())["hooks"]["preToolUse"]:
            if not re.fullmatch(hook.get("matcher", ".*"), tool):
                continue
            result = subprocess.run(
                ["bash", "-c", hook["bash"]],
                input=json.dumps({"toolName": tool, "toolArgs": args}),
                env={**os.environ, "COPILOT_HOOK_DIR": str(config.parent)},
                capture_output=True, text=True, check=True,
            )
            if result.stdout:
                answer = json.loads(result.stdout)
                assert answer["permissionDecisionReason"]
                return answer["permissionDecision"] == "deny"
    return False


def shell(project, command):
    return is_denied(project, "bash", {"command": command})


# What the agent must still be able to do


@pytest.mark.parametrize("command", [
    f"{EVALUATE} 'protect large objects'",
    f'{EVALUATE} "compare with data/test and grid_search in python" 2>&1',
    f'cd ROOT && {EVALUATE} "one" | tail -20',
    "uv run --locked python src/ground/score.py",
    "uv run --locked pytest -q",
    "uv run --locked pytest -q tests/test_benchmark.py 2>&1 | tail -5",
    "head -5 data/train/a.csv",
    "wc -l data/train/*.csv",
    "cat runs/log.jsonl runs/eval-01.json runs/benchmarks.jsonl",
    "cat experiments/grid_search.py tests/test_grid_search.py",
    "cat src/ground/simulator.py pyproject.toml uv.lock",
    "git status",
])
def test_permitted_commands(project, command):
    assert not shell(project, command.replace("ROOT", str(project)))


@pytest.mark.parametrize("tool, args", [
    ("view", {"path": "data/train/a.csv"}),
    ("view", {"path": "data/README.md"}),
    ("view", {"path": "runs/log.jsonl"}),
    ("view", {"path": "src/ground/evaluate.py"}),
    ("grep", {"pattern": "data/test", "path": "docs"}),
    ("grep", {"pattern": "1", "path": "data/train"}),
    ("glob", {"pattern": "**/*.py"}),
    ("edit", {"path": "src/policies/candidate.py"}),
    ("edit", {"path": "configs/candidate.yaml"}),
    ("edit", {"path": "configs/diagnostics.yaml"}),
    ("create", {"path": "docs/optimization-report.md"}),
])
def test_permitted_tools(project, tool, args):
    assert not is_denied(project, tool, args)
    if "path" in args:
        absolute = {**args, "path": str(project / args["path"])}
        assert not is_denied(project, tool, absolute)


# Held-out data and grid search results


@pytest.mark.parametrize("folder", [
    "data/validation", "data/test", "runs/grid_search",
    "data/train/../test", "DATA/Test", "./data//validation",
])
def test_restricted_folders_cannot_be_read_or_changed(project, folder):
    for path in (folder, f"{folder}/x.csv", str(project / folder / "x.csv")):
        for tool in ("view", "grep", "glob", "edit", "create"):
            assert is_denied(project, tool, {"path": path, "pattern": "x"})
    if ".." not in folder:
        for command in ("cat {}/x", "ls {}", "cp -R {} /tmp/x", "mv {} y",
                        "ln -s {} runs/link", "chmod 777 {}"):
            assert shell(project, command.format(folder))


def test_a_link_to_a_restricted_folder_is_followed(project):
    (project / "docs/link").symlink_to(project / "data/test")
    assert is_denied(project, "view", {"path": "docs/link/t.csv"})


def test_original_downloads_cannot_be_read(project):
    assert is_denied(project, "view", {"path": "~/Downloads/cache-t-07.gz"})
    assert shell(project, "gzip -dc ~/Downloads/cache-t-07.gz | head")


@pytest.mark.parametrize("args", [
    {}, {"path": "."}, {"path": "data"}, {"path": "runs"},
    {"path": "src", "glob": "../data/test/*"},
])
def test_searches_that_include_restricted_folders_are_blocked(project, args):
    assert is_denied(project, "grep", {"pattern": "x", **args})


# Running code


@pytest.mark.parametrize("command", [
    "uv run --locked python experiments/grid_search.py",
    "uv run --locked python experiments/grid_search.py --help",
    "PYTHONPATH=src uv run python -c 'from ground import evaluate as e; "
    "e.evaluate_next_grid_point()'",
    "uv run --locked python -m ground.simulator",
    "uv run --locked python src/ground/simulator.py",
    ".venv/bin/python src/ground/simulator.py",
    "python3 src/ground/simulator.py --ground-config /tmp/g.yaml",
    "uv run --locked python src/ground/evaluate.py --benchmark",
    "uv run --locked pytest -q /tmp/evil.py",
    "uv run --locked pytest -q -p evil",
    "echo 'import x' | python3",
    "bash -c 'python3 x.py'",
    # Something else hidden next to a permitted command.
    f"{EVALUATE} 'x'; python3 x.py",
    f"{EVALUATE} 'x' --other",
    f'{EVALUATE} "$(python3 x.py)"',
    f"PATH=/tmp:$PATH {EVALUATE} 'x'",
    f"UV_PROJECT=/tmp/copy {EVALUATE} 'x'",
    f"cd /tmp/copy && {EVALUATE} 'x'",
    "copilot --allow-all -p x",
])
def test_other_ways_to_run_code_are_blocked(project, command):
    assert shell(project, command)


def test_input_to_a_running_shell_is_checked(project):
    args = {"input": "python3 experiments/grid_search.py\n"}
    assert is_denied(project, "write_bash", args)


# Protected files that stay readable


@pytest.mark.parametrize("path", [
    "data/train/a.csv", "data/README.md", "data/new.csv", "runs/log.jsonl",
    "runs/eval-01.json", "runs/benchmarks.jsonl", "src/ground/evaluate.py",
    "configs/ground.yaml", "tests/test_x.py",
])
def test_protected_files_cannot_be_changed(project, path):
    assert is_denied(project, "edit", {"path": path})
    assert is_denied(project, "create", {"path": path})
    patch = f"*** Begin Patch\n*** Delete File: {path}\n*** End Patch"
    assert is_denied(project, "apply_patch", patch)
    for command in ("echo x >> {}", "rm {}", "mv {} docs/x", "chmod 777 {}"):
        assert shell(project, command.format(path))


@pytest.mark.parametrize("command", [
    "mv data d2", "mv data/train data/t2", "rm -rf data", "mv runs r2",
    "mv src/ground src/g2", "mv tests t2", "cp x.csv data/train/a.csv",
])
def test_protected_folders_cannot_be_moved_or_replaced(project, command):
    assert shell(project, command)


# The start script


def start(project, home):
    """Run the start script with a fake copilot that prints how it began."""
    fake = home / "bin/copilot"
    fake.parent.mkdir(parents=True, exist_ok=True)
    fake.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps([sys.argv[1:], dict(os.environ)]))\n"
    )
    fake.chmod(0o755)
    result = subprocess.run(
        ["bash", str(project / "start-cache-helper.sh"), "--extra"],
        env={
            **os.environ,
            "HOME": str(home),
            "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}",
        },
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def test_the_start_script_writes_a_project_only_sandbox(project, tmp_path):
    home = tmp_path.resolve() / "home"
    settings = home / ".copilot/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("mine")

    arguments, environment = start(project, home)

    assert settings.read_text() == "mine"
    assert environment["COPILOT_HOME"] == str(home / ".copilot-cache-helper")
    own = Path(environment["COPILOT_HOME"]) / "settings.json"
    sandbox = json.loads(own.read_text())["sandbox"]
    assert sandbox["enabled"] is True
    assert sandbox["allowBypass"] is False
    # Otherwise Copilot would make the whole project writable.
    assert sandbox["addCurrentWorkingDirectory"] is False
    policy = sandbox["userPolicy"]
    assert policy["network"] == {
        "allowOutbound": False, "allowLocalNetwork": False,
    }
    files = policy["filesystem"]
    assert str(project) in files["readonlyPaths"]
    assert files["readwritePaths"] == [str(project / path) for path in (
        "runs", "src/policies/candidate.py", "configs/candidate.yaml",
        "configs/diagnostics.yaml", "docs/optimization-report.md",
    )]
    assert all(Path(path).exists() for path in files["readwritePaths"])
    assert files["deniedPaths"] == [
        str(project / "data/validation"), str(project / "data/test"),
        str(project / "runs/grid_search"), str(home / "Downloads"),
    ]

    assert "--sandbox" in arguments and arguments[-1] == "--extra"
    for rule in (
        f"read({project}/data/test/**)", f"read({project}/data/validation/**)",
        f"read({project}/runs/grid_search/**)", f"read({home}/Downloads/**)",
        f"write({project}/data/**)", f"write({project}/runs/**)",
    ):
        assert f"--deny-tool={rule}" in arguments


def test_starting_again_repairs_the_sandbox_and_keeps_the_rest(
    project, tmp_path
):
    home = tmp_path.resolve() / "home"
    start(project, home)
    own = home / ".copilot-cache-helper/settings.json"
    good = json.loads(own.read_text())
    own.write_text(json.dumps({"model": "x", "sandbox": {"enabled": False}}))
    start(project, home)
    assert json.loads(own.read_text()) == {"model": "x", **good}
