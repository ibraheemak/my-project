"""Protect the evaluation records from direct agent modifications."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PROTECTED = ROOT / "runs"

WRITE_SIGNS = re.compile(
    r">(?!&)"
    r"|\btee\b"
    r"|\bsed\b[^|;&]*\s-i"
    r"|\bperl\b[^|;&]*\s-i"
    r"|\b(rm|mv|cp|truncate|dd|touch|ln|chmod|unlink|mkdir|rmdir)\b"
    r"|\b(rsync|install|wget|unzip)\b"
    r"|\bcurl\b[^|;&]*\s(-\w*o|--output|--remote-name)"
    r"|\btar\b[^|;&]*\s(-?\w*x|--extract)"
    r"|\bfind\b[^|;&]*\s-delete\b"
    r"|\bgit\s+(checkout|restore|rm|mv|apply|stash|reset|clean)\b"
    # open() counts only with a write mode, so reading a result is allowed.
    r"|\bopen\([^)]*[\"'][rbt]*[wax+][bt+]*\\?[\"']"
    r"|\.write|write_text|write_bytes|\bshutil\."
    r"|\bos\.(remove|rename|replace)|\.rename\("
    r"|Set-Content|Add-Content|Out-File|Remove-Item"
    r"|Move-Item|Copy-Item|New-Item",
    re.IGNORECASE,
)

# These can delete or revert runs/ without naming it.
GIT_WIPE = re.compile(
    r"\bgit\s+(clean\b|stash\b(?!\s+(list|show)\b)|reset\s+--hard\b"
    r"|(checkout|restore)\b[^|;&]*\s\.(?=\s|$))"
)

# The hypothesis is plain text, so its words are not checked. Only a quoted
# hypothesis at the start of the command is skipped, and never one in which the
# shell could run something. Anything after it is still checked.
HYPOTHESIS = re.compile(
    r"^\s*(?:uv\s+run\s+(?:--locked\s+)?)?python3?\s+"
    r"(?:\./)?src/ground/evaluate\.py\s+--hypothesis[\s=]+"
    r"(?:'[^']*'|\"[^\"$`\\]*\")"
)

# Discarding output is not a write.
DISCARDED_OUTPUT = re.compile(r"(?:\d|&)?>{1,2}\s*/dev/null(?![\w./-])")

PATCH_FILE = re.compile(
    r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$",
    re.MULTILINE,
)

# macOS usually ignores case in paths, so RUNS/ is the same folder.
PROTECTED_PATTERN = re.compile(
    r"(?<![\w.-])runs(?![\w.-])",
    re.IGNORECASE,
)


def is_protected(path):
    target = (ROOT / path.strip().replace("\\", "/")).resolve()
    target = Path(str(target).casefold())
    protected = Path(str(PROTECTED).casefold())

    return target == protected or protected in target.parents


def changes_runs(tool, args):
    if tool in ("view", "read", "grep", "glob"):
        return False

    if isinstance(args, str):
        return any(
            is_protected(p) for p in PATCH_FILE.findall(args)
        )

    if not isinstance(args, dict):
        return False

    patch = args.get("patch") or args.get("input") or ""

    if tool == "apply_patch" and isinstance(patch, str):
        if any(is_protected(p) for p in PATCH_FILE.findall(patch)):
            return True

    path = args.get("path") or args.get("file_path")

    if path:
        if is_protected(str(path)) and args.get("command") != "view":
            return True

    command = str(
        args.get("command") or args.get("input") or ""
    )
    command = HYPOTHESIS.sub("", command)
    command = DISCARDED_OUTPUT.sub("", command)

    if GIT_WIPE.search(command):
        return True

    return bool(
        PROTECTED_PATTERN.search(command.replace("\\", "/"))
        and WRITE_SIGNS.search(command)
    )


call = json.load(sys.stdin)

tool = call.get("toolName", call.get("tool_name", ""))
args = call.get("toolArgs", call.get("tool_input", {}))

if isinstance(args, str):
    try:
        args = json.loads(args)
    except ValueError:
        pass

if changes_runs(tool, args):
    print(json.dumps({
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "Blocked by the runs protection hook: "
            "files in runs/ must not be created, "
            "modified, or deleted by the agent. "
            "Only src/ground/evaluate.py writes them."
        ),
    }))
