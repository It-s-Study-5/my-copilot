"""Build a temporary Git tree for reviewing edits before staging."""
import os
from pathlib import Path
import subprocess
import tempfile


def working_tree_snapshot(root: Path, initial_tree: str) -> str:
    """Overlay tracked working-tree edits on initial_tree without updating the caller's index."""
    git_command = ["git", "--literal-pathspecs", "-C", str(root)]
    # The caller's index identifies dirty tracked paths, including deletions,
    # while respecting sparse checkouts. A fresh index has no working-tree stat cache.
    changed = subprocess.check_output(
        [*git_command, "diff-index", "--no-renames", "--diff-filter=MTD", "--name-only", "-z", initial_tree, "--"],
        stderr=subprocess.PIPE,
    )
    with tempfile.TemporaryDirectory(prefix="slop-edits-") as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"))

        def git(*args, data=None):
            return subprocess.check_output(
                [*git_command, *args], env=env, input=data, stderr=subprocess.PIPE,
            )

        git("read-tree", initial_tree)
        if changed:
            git("add", "--update", "--pathspec-from-file=-", "--pathspec-file-nul", data=changed)
        return git("write-tree").decode("ascii").strip()
