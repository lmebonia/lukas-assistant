"""Read-only window onto the PTS repo (origin/main) and Jira, the only tool a draft run may use.

Usage: ro.py show <path> | grep <pattern> [pathspec] | log [path] | ls <dir> | jira <KEY>
Arguments never reach git or acli as options. The repo comes from RO_REPO, set by the daemon.
"""
import os
import re
import subprocess
import sys

KEY = re.compile(r"PTS-\d{1,6}")
MAX_OUTPUT = 60_000


def _plain(value: str) -> str:
    if not value or value.startswith("-") or any(c in value for c in "\n\r\0"):
        raise ValueError(f"bad argument: {value!r}")
    return value


def build(args: list[str], repo: str) -> list[str]:
    if not args:
        raise ValueError("no command")
    cmd, rest = args[0], args[1:]
    git = ["git", "-C", repo]
    if cmd == "show" and len(rest) == 1:
        return git + ["show", f"origin/main:{_plain(rest[0])}"]
    if cmd == "grep" and len(rest) in (1, 2):
        if not rest[0] or any(c in rest[0] for c in "\n\r\0"):
            raise ValueError("bad pattern")
        argv = git + ["grep", "-n", "-I", "--no-color", "-e", rest[0], "origin/main"]
        return argv + (["--", _plain(rest[1])] if len(rest) == 2 else [])
    if cmd == "log" and len(rest) <= 1:
        argv = git + ["log", "--oneline", "-n", "30", "origin/main"]
        return argv + (["--", _plain(rest[0])] if rest else [])
    if cmd == "ls" and len(rest) == 1:
        return git + ["ls-tree", "--name-only", f"origin/main:{_plain(rest[0])}"]
    if cmd == "jira" and len(rest) == 1 and KEY.fullmatch(rest[0]):
        return ["acli", "jira", "workitem", "view", rest[0]]
    raise ValueError(f"not allowed: {' '.join(args)[:80]}")


def main() -> int:
    repo = os.environ.get("RO_REPO", "")
    try:
        argv = build(sys.argv[1:], repo)
        if not repo:
            raise ValueError("RO_REPO not set")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    res = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    sys.stdout.write(res.stdout[:MAX_OUTPUT])
    sys.stderr.write(res.stderr[-2000:])
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
