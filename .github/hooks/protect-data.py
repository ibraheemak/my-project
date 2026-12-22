"""Protect the project's trace data from agent modifications."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PROTECTED = ROOT / "data"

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
    # open() counts only with a write mode, so reading a trace is allowed.
    r"|\bopen\([^)]*[\"'][rbt]*[wax+][bt+]*\\?[\"']"
    r"|\.write|write_text|write_bytes|\bshutil\."
    r"|\bos\.(remove|rename|replace)|\.rename\("
    r"|Set-Content|Add-Content|Out-File|Remove-Item"
    r"|Move-Item|Copy-Item|New-Item",
    re.IGNORECASE,
)

# Discarding output is not a write.
DISCARDED_OUTPUT = re.compile(r"(?:\d|&)?>{1,2}\s*/dev/null(?![\w./-])")

PATCH_FILE = re.compile(
    r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$",
    re.MULTILINE,
)

# macOS usually ignores case in paths, so DATA/ is the same folder.
PROTECTED_PATTERN = re.compile(
    r"(?<![\w.-])data(?![\w.-])",
    re.IGNORECASE,
)


def is_protected(path):
    target = (ROOT / path.strip().replace("\\", "/")).resolve()
    target = Path(str(target).casefold())
    protected = Path(str(PROTECTED).casefold())

    return target == protected or protected in target.parents


def changes_data(tool, args):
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
    command = DISCARDED_OUTPUT.sub("", command)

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

if changes_data(tool, args):
    print(json.dumps({
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "Blocked by the data protection hook: "
            "files in data/ must not be created, "
            "modified, or deleted by the agent."
        ),
    }))
