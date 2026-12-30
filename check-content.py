"""Check Reader content work from a separate worktree, or its staged handoff."""
import argparse
from pathlib import Path
import stat
import subprocess
import sys


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args])


def content_file(path):
    parts = Path(path).parts
    if len(parts) < 4 or parts[0] != "development":
        return False
    suffix = Path(path).suffix
    if parts[1:3] == ("municipal_website", "data"):
        return suffix == ".json"
    if parts[1] != "municipal_intelligence_refresh":
        return False
    if parts[2] not in {"resident_geography", "decision_map"} and not parts[2].endswith("_narratives"):
        return False
    return suffix == ".json" or ("evidence" in parts[3:-1] and suffix in {
        ".txt", ".pdf", ".png", ".jpg", ".csv", ".xlsx",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, nargs="?", default=Path.cwd())
    parser.add_argument("--staged", action="store_true", help="Check only the staged files before a content commit")
    args = parser.parse_args()
    root = Path(git(args.checkout, "rev-parse", "--show-toplevel").decode().strip())
    source = Path(__file__).resolve().parent

    def repository(folder):
        return git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")

    if repository(root) != repository(source):
        sys.exit("Select a worktree of the same municipal website repository.")
    paths = set()
    blocked = set()

    def changed(*refs):
        # Keep both sides of renames. Refuse symlinks, executables and submodules.
        records = iter(git(root, "diff", "--raw", "-z", "--no-renames", *refs, "--").split(b"\0"))
        for header in records:
            if header:
                name = next(records).decode()
                paths.add(name)
                if header.split()[1] not in (b"100644", b"000000"):
                    blocked.add(name)

    if not args.staged:
        # The data checkout owns the shared .git directory even when detached.
        primary = Path(repository(root).decode().strip()).parent
        if root in (source, primary) or git(root, "branch", "--show-current").strip() in (b"main", b"codex/local-data"):
            sys.exit("Use a separate Reader content worktree. Shared preview and archive edits are blocked.")
        base = git(root, "merge-base", "origin/main", "HEAD").decode().strip()
        changed(base, "HEAD")
        changed()
        for name in git(root, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0"):
            if name:
                paths.add(name)
                mode = (root / name).lstat().st_mode
                if not stat.S_ISREG(mode) or mode & 0o111:
                    blocked.add(name)
    changed("--cached", "HEAD")
    blocked.update(name for name in paths if not content_file(name))
    if blocked:
        print("Content check failed. Keep these changes separate and request specific approval for UI work:", file=sys.stderr)
        for name in sorted(blocked):
            print(f"  {name}", file=sys.stderr)
        return 1
    print(f"Content paths OK ({len(paths)}). Evidence and rendering still require verification.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
