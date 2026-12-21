"""Protect the engineering ground and its configuration."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PROTECTED = (
    ROOT / "src/ground",
    ROOT / "configs/ground.yaml",
)

WRITE_SIGNS = re.compile(
    r">(?!&)"
    r"|\btee\b"
    r"|\bsed\b[^|;&]*\s-i"
    r"|\bperl\b[^|;&]*\s-i"
    r"|\b(rm|mv|cp|truncate|dd|touch|ln|chmod|unlink|mkdir|rmdir)\b"
    r"|\bgit\s+(checkout|restore|rm|mv|apply|stash|reset|clean)\b"
    r"|\bopen\(|\.write|write_text|write_bytes"
    r"|\bos\.(remove|rename|replace)|\.rename\("
    r"|Set-Content|Add-Content|Out-File|Remove-Item"
    r"|Move-Item|Copy-Item|New-Item",
    re.IGNORECASE,
)

PATCH_FILE = re.compile(
    r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$",
    re.MULTILINE,
)

PROTECTED_PATTERN = re.compile(
    r"(?<![\w.-])"
    r"(?:src/ground|configs/ground\.yaml)"
    r"(?![\w.-])"
)


def is_protected(path):
    target = (ROOT / path.strip().replace("\\", "/")).resolve()

    return any(
        target == protected or protected in target.parents
        for protected in PROTECTED
    )


def changes_ground(tool, args):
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

if changes_ground(tool, args):
    print(json.dumps({
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            "Blocked by the ground protection hook: "
            "src/ground/ and configs/ground.yaml "
            "must not be modified by the agent."
        ),
    }))