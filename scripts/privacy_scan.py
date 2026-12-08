#!/usr/bin/env python3
"""Fail-closed privacy scan for the publishable Skill repository.

The scan is intentionally conservative: it catches known credentials, machine-specific
paths, caller-supplied deny terms, repository-local denylist files, and any media file.
It cannot prove that unknown personal information is absent, so a human review remains
required before publishing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Iterable

TEXT_EXTENSIONS = {
    ".md",
    ".txt",
    ".json",
    ".csv",
    ".py",
    ".ps1",
    ".sh",
    ".toml",
    ".yml",
    ".yaml",
}
SPECIAL_TEXT_NAMES = {".gitignore", ".gitattributes"}
MEDIA_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".heic",
    ".tif",
    ".tiff",
    ".mp4",
    ".mov",
    ".m4v",
    ".mkv",
    ".mp3",
    ".wav",
    ".m4a",
    ".aac",
    ".flac",
}
SKIP_DIR_NAMES = {".git", "__pycache__", ".venv"}
CREDENTIAL_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".npmrc",
    ".pypirc",
    ".netrc",
}

_GITHUB_CLASSIC = re.compile(r"\bghp_[A-Za-z0-9]{32,}\b")
_GITHUB_FINE_GRAINED = re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")
_OTHER_TOKENS = re.compile(
    r"\b(?:AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_-]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{20,}|sk-[A-Za-z0-9]{32,})\b"
)
_PRIVATE_KEY_HEADER = re.compile(
    "-----BEGIN" + r"[ \t]+(?:[A-Z0-9]+[ \t]+)?" + "PRIVATE" + r"[ \t]+KEY-----",
    re.IGNORECASE,
)
_BEARER_TOKEN = re.compile(r"\bBearer[ \t]+[A-Za-z0-9._~+/=-]{20,}\b", re.IGNORECASE)
_ASSIGNMENT = re.compile(r"\b([A-Za-z][A-Za-z0-9_-]*)\b[ \t]*(?:=|:)[ \t]*(.*)")
_CREDENTIAL_NAMES = {
    "password",
    "passwd",
    "pwd",
    "token",
    "secret",
    "api-key",
    "api_key",
    "apikey",
    "access-key",
    "access_key",
}
_SAFE_ASSIGNMENT_VALUES = {
    "",
    "...",
    "******",
    "<redacted>",
    "[redacted]",
    "null",
    "none",
    "your-token-here",
    "placeholder",
}
_SAFE_ASSIGNMENT_PREFIXES = (
    "$",
    "%",
    "${",
    "{{",
    "<",
    "os.environ",
    "os.getenv",
    "getenv(",
    "process.env",
    "env(",
)

_REAL_WINDOWS_USER_DIRS = re.compile(
    r"(?i)\b(?:[C-F]):\\(?:Users|Documents|Desktop|Downloads|Pictures|Videos|Music)"
    r"\\(?:[^\\\s\"'<>|]+)"
)
_REAL_UNIX_HOME = re.compile(r"(?i)(?:/home|/Users)/(?!example(?:/|\b))[^/\s]+")
_WINDOWS_BACKSLASH_RUN = re.compile(r"\\{2,}")


def _is_denylist_filename(name: str) -> bool:
    lowered = name.casefold()
    return (
        lowered.startswith(".privacy-blocklist")
        or "denylist" in lowered
        or lowered in {".deny", ".deny.local", "deny.txt"}
    )


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _path_variants(path: Path) -> list[str]:
    raw = str(path)
    variants = {
        raw,
        raw.replace("\\", "/"),
        raw.replace("/", "\\"),
        raw.replace("\\", "\\\\"),
        raw.replace("/", "//"),
    }
    return sorted({value for value in variants if len(value) >= 6}, key=len, reverse=True)


def _sensitive_path_values(root: Path) -> list[str]:
    candidates = [root, Path.cwd(), Path.home()]
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        candidates.append(Path(user_profile))
    values: list[str] = []
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            resolved = candidate
        values.extend(_path_variants(resolved))
    return sorted(set(values), key=len, reverse=True)


def _redaction_values(root: Path, deny_terms: Iterable[str]) -> list[str]:
    values = _sensitive_path_values(root)
    values.extend(term for term in deny_terms if term)
    try:
        home_name = Path.home().name
    except OSError:
        home_name = ""
    if len(home_name) >= 4:
        values.append(home_name)
    return sorted(set(values), key=len, reverse=True)


def _safe_display(value: str, redactions: Iterable[str]) -> str:
    result = value
    for secret in redactions:
        if secret:
            result = re.sub(re.escape(secret), "<redacted>", result, flags=re.IGNORECASE)
    return result


def _finding(
    code: str,
    relative_path: Path,
    line: int,
    message: str,
    redactions: Iterable[str],
) -> dict[str, str]:
    return {
        "code": code,
        "path": _safe_display(relative_path.as_posix(), redactions),
        "line": str(line),
        "message": message,
    }


def _dedupe(findings: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str, str]] = set()
    result: list[dict[str, str]] = []
    for item in findings:
        key = (item["code"], item["path"], item["line"], item["message"])
        if key not in seen:
            seen.add(key)
            result.append(item)
    return sorted(result, key=lambda item: (item["path"], int(item["line"]), item["code"]))


def _normalized_path_text(line: str) -> str:
    return _WINDOWS_BACKSLASH_RUN.sub(r"\\", line)


def _credential_patterns_in_line(line: str) -> list[str]:
    patterns: list[str] = []
    if _GITHUB_CLASSIC.search(line) or _GITHUB_FINE_GRAINED.search(line):
        patterns.append("GitHub token")
    if _OTHER_TOKENS.search(line):
        patterns.append("provider token")
    if _PRIVATE_KEY_HEADER.search(line):
        patterns.append("private-key header")
    if _BEARER_TOKEN.search(line):
        patterns.append("bearer token")
    assignment = _ASSIGNMENT.search(line)
    if assignment:
        name = assignment.group(1).casefold()
        value = assignment.group(2).strip().strip("\"'").strip()
        if name in _CREDENTIAL_NAMES and value:
            lowered = value.casefold()
            if lowered not in _SAFE_ASSIGNMENT_VALUES and not lowered.startswith(
                _SAFE_ASSIGNMENT_PREFIXES
            ):
                patterns.append("credential assignment")
    return patterns


def _private_path_in_line(line: str, path_values: Iterable[str]) -> bool:
    normalized = _normalized_path_text(line)
    lowered = normalized.casefold()
    if any(value.casefold() in lowered for value in path_values):
        return True
    return bool(_REAL_WINDOWS_USER_DIRS.search(normalized) or _REAL_UNIX_HOME.search(normalized))


def _iter_files(root: Path) -> Iterable[Path]:
    for current_dir, dir_names, file_names in os.walk(root):
        dir_names[:] = sorted(name for name in dir_names if name not in SKIP_DIR_NAMES)
        for file_name in sorted(file_names):
            yield Path(current_dir) / file_name


def _load_denylist(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8-sig")
    stripped = text.strip()
    if stripped.startswith("["):
        payload = json.loads(stripped)
        if not isinstance(payload, list) or not all(isinstance(item, str) for item in payload):
            raise ValueError("denylist JSON must be an array of strings")
        return [item.strip() for item in payload if item.strip()]
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def scan_repository(root: Path, deny_terms: list[str]) -> list[dict[str, str]]:
    """Return privacy findings. An empty list means the static scan passed."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise NotADirectoryError(str(root))

    terms = sorted({term.strip() for term in deny_terms if term.strip()}, key=len, reverse=True)
    path_values = _sensitive_path_values(root)
    redactions = _redaction_values(root, terms)
    findings: list[dict[str, str]] = []

    for file_path in _iter_files(root):
        relative = file_path.relative_to(root)
        name = file_path.name
        lowered_name = name.casefold()
        suffix = file_path.suffix.casefold()

        if _is_denylist_filename(name):
            findings.append(
                _finding(
                    "denylist_in_repository",
                    relative,
                    0,
                    "Repository-local denylist files must not be published.",
                    redactions,
                )
            )

        if lowered_name in CREDENTIAL_FILENAMES:
            findings.append(
                _finding(
                    "credential_file",
                    relative,
                    0,
                    "Credential files must not be present in the repository.",
                    redactions,
                )
            )

        if suffix in MEDIA_EXTENSIONS:
            findings.append(
                _finding(
                    "media_file",
                    relative,
                    0,
                    "Media files are forbidden in the publishable repository.",
                    redactions,
                )
            )
            continue

        if not (suffix in TEXT_EXTENSIONS or name in SPECIAL_TEXT_NAMES):
            continue

        relative_text = relative.as_posix().casefold()
        for term in terms:
            if term.casefold() in relative_text:
                findings.append(
                    _finding(
                        "denied_term",
                        relative,
                        0,
                        "Denied term occurs in the file path.",
                        redactions,
                    )
                )

        try:
            with file_path.open("r", encoding="utf-8-sig", errors="replace") as handle:
                for line_number, line in enumerate(handle, start=1):
                    folded_line = line.casefold()
                    for term in terms:
                        if term.casefold() in folded_line:
                            findings.append(
                                _finding(
                                    "denied_term",
                                    relative,
                                    line_number,
                                    "Denied term matched; value withheld.",
                                    redactions,
                                )
                            )
                    for pattern_name in _credential_patterns_in_line(line):
                        findings.append(
                            _finding(
                                "credential_pattern",
                                relative,
                                line_number,
                                f"Possible {pattern_name} detected; value withheld.",
                                redactions,
                            )
                        )
                    if _private_path_in_line(line, path_values):
                        findings.append(
                            _finding(
                                "private_path",
                                relative,
                                line_number,
                                "Machine-specific or private path pattern detected; value withheld.",
                                redactions,
                            )
                        )
        except OSError:
            findings.append(
                _finding(
                    "unreadable_text",
                    relative,
                    0,
                    "Text-like file could not be read; privacy status is unknown.",
                    redactions,
                )
            )

    return _dedupe(findings)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Fail-closed privacy scan for a publishable Skill repository."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="Repository directory to scan (default: current directory).",
    )
    parser.add_argument(
        "--deny-term",
        action="append",
        default=[],
        metavar="TERM",
        help="Literal term to reject case-insensitively. Repeat for multiple terms.",
    )
    parser.add_argument(
        "--denylist",
        type=Path,
        help="Optional line-based or JSON-array denylist stored outside the repository.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable findings without sensitive matched values.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    root = args.root.expanduser().resolve()
    if not root.is_dir():
        print("privacy scan failed: --root is not a directory", file=sys.stderr)
        return 2

    terms = list(args.deny_term)
    extra_findings: list[dict[str, str]] = []
    if args.denylist:
        deny_path = args.denylist.expanduser().resolve()
        if _is_relative_to(deny_path, root):
            redactions = _redaction_values(root, terms)
            extra_findings.append(
                _finding(
                    "denylist_in_repository",
                    deny_path.relative_to(root),
                    0,
                    "The supplied denylist is inside the repository and must not be published.",
                    redactions,
                )
            )
        try:
            terms.extend(_load_denylist(deny_path))
        except (OSError, ValueError, json.JSONDecodeError):
            print("privacy scan failed: unable to read denylist", file=sys.stderr)
            return 2

    try:
        findings = scan_repository(root, terms)
    except (NotADirectoryError, OSError):
        print("privacy scan failed: unable to scan repository", file=sys.stderr)
        return 2
    findings = _dedupe(findings + extra_findings)

    if args.json:
        payload = {
            "status": "failed" if findings else "passed",
            "finding_count": len(findings),
            "findings": findings,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif findings:
        print(f"privacy scan failed: {len(findings)} finding(s)")
        for item in findings:
            print(f"{item['path']}:{item['line']}: {item['code']}: {item['message']}")
    else:
        print("privacy scan passed")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
