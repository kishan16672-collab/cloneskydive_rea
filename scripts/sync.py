#!/usr/bin/env python3
"""One-command sync of the local workspace to GitHub.

Usage:
    python scripts/sync.py "Describe the change"
    python scripts/sync.py --status
    python scripts/sync.py "WIP" --no-push

Requires git configured with credentials for github.com (Git Credential Manager
or an SSH key). Never prints or stores tokens.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=check,
        text=True,
        capture_output=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message", nargs="?", help="Commit message")
    parser.add_argument("--status", action="store_true", help="Show working tree status and exit")
    parser.add_argument("--no-push", action="store_true", help="Commit locally without pushing")
    parser.add_argument("--branch", default=None, help="Branch to push (default: current branch)")
    args = parser.parse_args(argv)

    if args.status:
        print(run("status", "--short", check=False).stdout.strip() or "Working tree clean")
        return 0

    run("rev-parse", "--is-inside-work-tree")
    run("add", "-A")

    staged = run("diff", "--cached", "--quiet", check=False)
    if staged.returncode == 0:
        print("Nothing to commit; working tree clean.")
        changed = True
    else:
        message = args.message or "Update project files"
        result = run("commit", "-m", message)
        print(result.stdout.strip())
        changed = True

    if args.no_push:
        return 0

    branch = args.branch or run("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    remote = run("remote", "get-url", "origin", check=False)
    if remote.returncode != 0:
        print("No 'origin' remote configured; skipping push.", file=sys.stderr)
        return 1
    if changed:
        push = run("push", "origin", f"HEAD:{branch}", check=False)
        if push.returncode != 0:
            print(push.stderr.strip(), file=sys.stderr)
            return push.returncode
        print(f"Pushed to origin/{branch}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
