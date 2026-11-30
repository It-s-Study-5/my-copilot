from pathlib import Path
import json
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from model_client import ModelError
from slop_agent import review, review_paths


class SlopAgentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.git("init", "-q")
        self.source = "frontend/src/article.js"
        self.stage(self.source, "export function saveTitle() { return true; }")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, check=True)

    def stage(self, path, source):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source)
        self.git("add", "--", path)

    def test_model_selects_tool_and_receives_actual_staged_evidence(self):
        self.stage("backend/config/key.js", "HIDDEN CONFIG")
        self.stage("frontend/src/article.test.js", "HIDDEN TEST saveTitle")
        (self.root / self.source).write_text("WORKTREE_ONLY")
        model = Mock(side_effect=[
            {"hypothesis": "중복 정의가 있을 수 있다.", "tool": "staged_symbol", "symbol": "saveTitle"},
            {"feedback": "선언 한 곳을 찾았습니다. 중복은 확인되지 않았습니다."},
        ])
        result = review(self.root, "제목을 저장해줘", ask_model=model)
        self.assertEqual(result["status"], "pass", result)
        first, second = (call.args[0] for call in model.call_args_list)
        for text in (first, second):
            self.assertNotIn("WORKTREE_ONLY", text)
            self.assertNotIn("HIDDEN", text)
            self.assertIn("제목을 저장해줘", text)
        evidence = result["evidence"]
        self.assertEqual([(m["path"], m["line"]) for m in evidence["matches"]], [(self.source, 1)])
        self.assertEqual(json.loads(second.splitlines()[-1])["evidence"], evidence)

    def test_rejects_command_like_argument(self):
        model = Mock(return_value={"hypothesis": "확인", "tool": "staged_symbol", "symbol": "../.env"})
        self.assertEqual(review(self.root, "inspect", ask_model=model)["status"], "unchecked")
        self.assertEqual(model.call_count, 1)

    def test_stops_before_sending_obvious_credentials(self):
        self.stage(self.source, 'const password = "example-literal-value";')
        model = Mock()
        result = review(self.root, "inspect", ask_model=model)
        self.assertEqual(result["status"], "unchecked")
        self.assertNotIn("example-literal-value", str(result))
        model.assert_not_called()

    def test_model_failure_keeps_tool_result(self):
        model = Mock(side_effect=[{"hypothesis":"확인","tool":"debug_traces","symbol":""},
                                  ModelError("연결이 실패했습니다.")])
        self.stage(self.source, 'console.log("test");')
        result = review(self.root, "inspect", ask_model=model)
        self.assertEqual(result["status"], "unchecked")
        self.assertEqual(result["evidence"]["count"], 1)
        self.assertIn("연결", result["reason"])

    def test_rust_diff_uses_generic_tools_and_rejects_inapplicable_probe(self):
        self.git("rm", "--cached", self.source)
        self.stage("crates/ledger/src/lib.rs", "pub fn total() -> i64 { 7 }")
        model = Mock(side_effect=[{"hypothesis": "반환값 확인", "tool": "staged_diff", "symbol": ""},
                                  {"feedback": "total은 7을 반환하도록 작성됐습니다."}])
        result = review(self.root, "inspect", ask_model=model)
        self.assertEqual(result["status"], "pass", result)
        plan_tools = model.call_args_list[0].args[1]["properties"]["tool"]["enum"]
        self.assertEqual(set(plan_tools), {"staged_diff", "staged_symbol"})
        self.assertIn("pub fn total", result["evidence"]["diff"])
        model = Mock(return_value={"hypothesis": "확인", "tool": "article_title", "symbol": ""})
        with patch("slop_agent.check") as probe:
            self.assertEqual(review(self.root, "inspect", ask_model=model)["status"], "unchecked")
            probe.assert_not_called()

    def test_index_resources_and_unusual_paths_stay_out_of_model_context(self):
        self.git("rm", "--cached", self.source)
        self.stage("pkg/[custom].gleam", "pub fn 배송() { 4 }")
        for name in ("docs/example.rs", "private/credentials.rs", ".hidden.rs", "sample.csv"):
            self.stage(name, "HIDDEN 배송")
        binary = self.root / "mixed.rs"
        binary.write_bytes(b"HIDDEN\0" + "배송".encode())
        self.root.joinpath("link.rs").symlink_to("HIDDEN")
        self.git("add", "mixed.rs", "link.rs")
        self.assertEqual(review_paths(self.root), ["pkg/[custom].gleam"])
        model = Mock(side_effect=[{"hypothesis": "찾기", "tool": "staged_symbol", "symbol": "배송"},
                                  {"feedback": "한 건"}])
        result = review(self.root, "inspect", ask_model=model)
        self.assertEqual(result["evidence"]["matches"],
                         [{"path": "pkg/[custom].gleam", "line": 1, "source": "pub fn 배송() { 4 }"}])
        for call in model.call_args_list:
            self.assertNotIn("HIDDEN", call.args[0])

    def test_deletion_is_reviewed_and_very_large_diffs_are_identified_as_partial(self):
        self.git("-c", "user.name=qa", "-c", "user.email=qa@test", "commit", "-qm", "base",
                 "--no-gpg-sign")
        self.git("rm", self.source)
        self.stage("new.ml", "let number = 1\n" * 3000)
        model = Mock(side_effect=[{"hypothesis": "확인", "tool": "staged_diff", "symbol": ""},
                                  {"feedback": "변경 일부 확인"}])
        result = review(self.root, "inspect", ask_model=model)
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(set(review_paths(self.root)), {self.source, "new.ml"})
        self.assertTrue(result["evidence"]["partial"])
        self.assertLessEqual(len(result["evidence"]["diff"]), 12000)

    def test_gate_supplied_probe_result_is_reused(self):
        model = Mock(side_effect=[{"hypothesis": "확인", "tool": "article_title", "symbol": ""},
                                  {"feedback": "비어 있는 제목은 통과하지 않았습니다."}])
        checks = {"article_title": {"status": "pass", "details": {"cases": []}}}
        with patch("slop_agent.check") as probe:
            result = review(self.root, "inspect", checks=checks, findings=[], ask_model=model)
        self.assertEqual(result["evidence"], checks["article_title"])
        probe.assert_not_called()
