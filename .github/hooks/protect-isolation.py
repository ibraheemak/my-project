"""Keep the agent away from held-out data, grid search and the simulator.

The other hooks block writes to data/, runs/, tests/ and the ground. This one
adds what they do not cover: reading restricted paths, and running Python in any
way other than the permitted commands.

A hook only sees the text of a command, so it can be tricked. The sandbox in
start-cache-helper.sh is the real wall for shell commands.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RESTRICTED = (
    ROOT / "data/validation",
    ROOT / "data/test",
    ROOT / "runs/grid_search",
    Path.home().resolve() / "Downloads",
)

# The same places in the text of a command. grid_search.py may be read.
RESTRICTED_TEXT = re.compile(
    r"data/+(\./+)*(validation|test)(?![\w-])"
    r"|(?<![\w-])grid_search(?![\w.-])|(?<![\w-])grid_search/"
    r"|(?<![\w-])downloads(?![\w-])",
    re.IGNORECASE,
)

# The only ways to run Python. A double-quoted hypothesis must not contain
# anything the shell would run.
PERMITTED = re.compile(
    r"(?<![\w./=-])uv\s+run\s+--locked\s+(?:"
    r"python3?\s+(?:\./)?src/ground/(?:"
    r"evaluate\.py\s+--hypothesis[\s=]+(?:'[^']*'|\"[^\"$`\\]*\")"
    r"|score\.py)"
    r"|pytest(?:\s+(?:-q|-v|-x|tests/\w+\.py))*"
    r")(?=\s*(?:$|[\n;|&)]|\d?>))"
)
PROGRAMS = re.compile(
    r"(?<![\w.-])(?:python[\d.]*|uvx?|pytest|copilot)(?![\w.-])", re.IGNORECASE
)
# These could make a permitted command run other code, or in another folder.
REDIRECTED = re.compile(r"\b(?:\w*PATH|PYTHON\w*|UV_\w+)=|\b(?:cd|pushd)\b")
ENTER_PROJECT = re.compile(
    r"\bcd\s+(['\"]?)" + re.escape(str(ROOT)) + r"/?\1(?=\s*(?:$|[\n;&]))"
)


def is_restricted(path):
    # resolve() follows "..", and links. macOS usually ignores case.
    target = Path(str((ROOT / Path(path).expanduser()).resolve()).casefold())
    return any(
        target.is_relative_to(str(folder).casefold()) for folder in RESTRICTED
    )


def contains_restricted(path):
    target = (ROOT / Path(path).expanduser()).resolve()
    return any(folder.is_relative_to(target) for folder in RESTRICTED)


def check_command(command):
    command = ENTER_PROJECT.sub("", command)
    rest = PERMITTED.sub("", command)

    if RESTRICTED_TEXT.search(re.sub(r"[\\'\"]", "", rest)):
        return "held-out data and grid search results are off limits."
    if PROGRAMS.search(rest):
        return (
            "Python may only run as 'uv run --locked python "
            "src/ground/evaluate.py --hypothesis \"...\"', 'uv run --locked "
            "python src/ground/score.py' or 'uv run --locked pytest -q'."
        )
    if rest != command and REDIRECTED.search(rest):
        return "run this from the project folder, without changing variables."
    return None


def check(tool, args):
    """Return why the call is blocked, or None."""
    if not isinstance(args, dict):
        return None  # A patch: the other hooks check what it writes.

    if "bash" in tool or "shell" in tool:
        text = [args.get(key) for key in ("command", "input")]
        return check_command("\n".join(t for t in text if isinstance(t, str)))

    keys = ["path", "file_path", "paths", "glob"]
    if tool == "glob":
        keys.append("pattern")
    paths = []
    for key in keys:
        value = args.get(key)
        paths += value if isinstance(value, list) else [value]
    paths = [path for path in paths if isinstance(path, str) and path]

    if any(is_restricted(p) or RESTRICTED_TEXT.search(p) for p in paths):
        return "held-out data and grid search results are off limits."
    if tool in ("grep", "rg", "search") and contains_restricted(
        args.get("path") or "."
    ):
        return (
            "this search would include restricted folders. Search a narrower "
            "path, such as src, docs, data/train or runs/log.jsonl."
        )
    return None


call = json.load(sys.stdin)

tool = call.get("toolName", call.get("tool_name", ""))
args = call.get("toolArgs", call.get("tool_input", {}))

if isinstance(args, str):
    try:
        args = json.loads(args)
    except ValueError:
        pass

reason = check(tool, args)
if reason:
    print(json.dumps({
        "permissionDecision": "deny",
        "permissionDecisionReason": "Blocked by the isolation hook: " + reason,
    }))
