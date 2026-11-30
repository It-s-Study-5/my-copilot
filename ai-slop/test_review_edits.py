import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from review_edits import working_tree_snapshot


class PreviewTreeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args]).decode().strip()

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def test_working_changes_and_delete_appear_only_in_snapshot(self):
        self.write("src/서비스 [1].py", "staged")
        self.write("lib/new-file.go", "new staged")
        self.write("lib/removed.go", "gone")
        self.write("docs/demo", "outside")
        self.git("add", ".")
        original = self.git("write-tree")
        self.write("src/서비스 [1].py", "working")
        self.write("lib/new-file.go", "new working")
        (self.root / "lib/removed.go").unlink()
        self.write("docs/demo", "working docs")
        self.write("backend/.env", "private")
        self.write("src/new.py", "untracked")
        self.git("add", "-N", "src/new.py")
        before = self.git("status", "--porcelain")
        snapshot = working_tree_snapshot(self.root, original)
        self.assertEqual(self.git("show", snapshot + ":src/서비스 [1].py"), "working")
        self.assertEqual(self.git("show", snapshot + ":lib/new-file.go"), "new working")
        self.assertEqual(self.git("show", snapshot + ":docs/demo"), "working docs")
        self.assertEqual(set(self.git("ls-tree", "-rz", "--name-only", snapshot).rstrip("\0").split("\0")),
                         {"src/서비스 [1].py", "lib/new-file.go", "docs/demo"})
        self.assertEqual(self.git("write-tree"), original)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_existing_alternate_index_and_root_level_file(self):
        self.write("main.rs", "before")
        self.git("add", "main.rs")
        initial_tree = self.git("write-tree")
        custom_index = str(self.root / ".git/custom-index")
        with patch.dict(os.environ, {"GIT_INDEX_FILE": custom_index}):
            self.git("read-tree", initial_tree)
            self.write("main.rs", "after")
            snapshot = working_tree_snapshot(self.root, initial_tree)
            self.assertEqual(self.git("show", snapshot + ":main.rs"), "after")
            self.assertEqual(self.git("show", ":main.rs"), "before")
            with self.assertRaises(subprocess.CalledProcessError):
                working_tree_snapshot(self.root, "0000000000000000000000000000000000000000")
            self.assertEqual(self.git("write-tree"), initial_tree)
        self.assertEqual(self.git("write-tree"), initial_tree)
