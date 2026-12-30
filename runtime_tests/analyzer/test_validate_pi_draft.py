"""Focused tests for evidence validation and the workflow approval gate."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from runtime_tests.analyzer.validate_pi_draft import evidence_pack, validate_draft
from runtime_tests.workflow.workflow import analyze_task, approve_task, attach_pi_draft, create_task


class PiEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / "README.md").write_text(
            "# Example\nRequires Python 2.7 and Theano 0.7.\nRun: python train.py --small\n",
            encoding="utf-8",
        )
        self.pack = evidence_pack(self.repo, ["README.md"])

    def valid_draft(self) -> dict:
        return {
            "claims": [{
                "type": "version", "value": "Python 2.7", "evidence_id": "README.md:L2",
                "evidence_quote": "Requires Python 2.7 and Theano 0.7.",
            }],
            "observed_install_or_build_commands": [],
            "candidate_bounded_smoke_test": {
                "source_command": "python train.py --small", "evidence_id": "README.md:L3",
                "evidence_quote": "Run: python train.py --small", "confidence": "medium",
            },
        }

    def test_valid_citation_passes(self) -> None:
        self.assertTrue(validate_draft(self.pack, self.valid_draft())["passed"])

    def test_quote_from_omitted_prompt_line_fails(self) -> None:
        self.pack["allowed_evidence_ids"] = {"README.md:L3"}
        result = validate_draft(self.pack, self.valid_draft())
        self.assertFalse(result["passed"])
        self.assertIn("outside the lines supplied", " ".join(result["errors"]))

    def test_invented_command_and_quote_fail(self) -> None:
        draft = self.valid_draft()
        draft["candidate_bounded_smoke_test"]["source_command"] = "python setup.py test"
        result = validate_draft(self.pack, draft)
        self.assertFalse(result["passed"])
        self.assertIn("proposed command is not present", " ".join(result["errors"]))
        draft["claims"][0]["evidence_quote"] = "Requires Keras and TensorFlow."
        self.assertFalse(validate_draft(self.pack, draft)["passed"])

    def test_path_outside_allowlist_fails(self) -> None:
        (self.root / "secret.txt").write_text("outside", encoding="utf-8")
        with self.assertRaises(ValueError):
            evidence_pack(self.repo, ["../secret.txt"])

    def command_draft(self, source: str, command: str, quote: str | None = None) -> tuple[dict, dict]:
        (self.repo / "README.md").write_text(source + "\n", encoding="utf-8")
        reference = {"evidence_id": "README.md:L1", "evidence_quote": quote or source}
        return evidence_pack(self.repo, ["README.md"]), {
            "claims": [{"type": "command", "value": command, **reference}],
            "observed_install_or_build_commands": [{"command": command, **reference}],
            "candidate_bounded_smoke_test": {"source_command": command, **reference},
        }

    def test_full_environment_command_passes(self) -> None:
        source = "THEANO_FLAGS=device=cpu,floatX=float32 python train.py --small ./data/input.txt"
        pack, draft = self.command_draft(source, source)
        self.assertTrue(validate_draft(pack, draft)["passed"])

    def test_omitted_environment_and_cropped_quote_fail_all_command_fields(self) -> None:
        source = "THEANO_FLAGS=device=cpu python train.py --small"
        partial = "python train.py --small"
        pack, draft = self.command_draft(source, partial, partial)
        result = validate_draft(pack, draft)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["errors"]), 3)
        self.assertTrue(all("incomplete or altered" in error for error in result["errors"]))

    def test_omitted_arguments_paths_and_chain_fail(self) -> None:
        for source, partial in [
            ("python train.py --small", "python train.py"),
            ("python train.py ./data/input.txt", "python train.py"),
            ("make && ./train heart_scale", "make"),
            ("python train.py > result.log", "python train.py"),
        ]:
            with self.subTest(source=source):
                pack, draft = self.command_draft(source, partial)
                self.assertFalse(validate_draft(pack, draft)["passed"])

    def test_supported_documentation_wrappers_pass(self) -> None:
        for source, command in [
            ("Run: python train.py --small", "python train.py --small"),
            ("`python train.py --small`", "python train.py --small"),
            ("```python train.py --small```", "python train.py --small"),
            ("$ python train.py --small", "python train.py --small"),
            ("2. `pip install -r requirements.txt`", "pip install -r requirements.txt"),
            ("  python train.py --small  ", "python train.py --small"),
            ("On Unix systems, type `make' to build the `train', `predict',", "make"),
            ("Type `train heart_scale', and the program will read the training", "train heart_scale"),
        ]:
            with self.subTest(source=source):
                pack, draft = self.command_draft(source, command)
                self.assertTrue(validate_draft(pack, draft)["passed"])

    def test_unknown_prose_and_ambiguous_inline_commands_fail(self) -> None:
        for source in ("For installation consider make or pip.", "Run `make` then run `./train heart_scale`."):
            pack, draft = self.command_draft(source, "make")
            self.assertFalse(validate_draft(pack, draft)["passed"])

    def test_compact_rst_shell_prompt_preserves_all_arguments(self) -> None:
        source = "    ``$deepwalk --input example_graphs/karate.adjlist --output karate.embeddings``"
        command = "deepwalk --input example_graphs/karate.adjlist --output karate.embeddings"
        pack, draft = self.command_draft(source, command)
        self.assertTrue(validate_draft(pack, draft)["passed"])
        pack, draft = self.command_draft(source, "deepwalk --input example_graphs/karate.adjlist")
        self.assertFalse(validate_draft(pack, draft)["passed"])

    def test_uppercase_and_embedded_shell_variables_are_not_stripped(self) -> None:
        for source, command in [
            ("``$PYTHON --version``", "$PYTHON --version"),
            ('python train.py --input "$DATA_PATH"', 'python train.py --input "$DATA_PATH"'),
        ]:
            pack, draft = self.command_draft(source, command)
            self.assertTrue(validate_draft(pack, draft)["passed"])
            draft["claims"][0]["value"] = command.replace("$", "")
            self.assertFalse(validate_draft(pack, draft)["passed"])

    def test_multiline_command_requires_review(self) -> None:
        (self.repo / "README.md").write_text("THEANO_FLAGS=device=cpu \\\npython train.py --small\n", encoding="utf-8")
        pack = evidence_pack(self.repo, ["README.md"])
        draft = {"claims": [{"type": "command", "value": "python train.py --small", "evidence_id": "README.md:L2", "evidence_quote": "python train.py --small"}]}
        result = validate_draft(pack, draft)
        self.assertFalse(result["passed"])
        self.assertIn("multiline", " ".join(result["errors"]))

    def test_wrapped_rst_option_continuation_requires_review(self) -> None:
        (self.repo / "README.md").write_text("    deepwalk --input graph.mat\n    --workers 1 --output graph.emb\n", encoding="utf-8")
        pack = evidence_pack(self.repo, ["README.md"])
        draft = {"claims": [{"type": "command", "value": "deepwalk --input graph.mat", "evidence_id": "README.md:L1", "evidence_quote": "deepwalk --input graph.mat"}]}
        self.assertFalse(validate_draft(pack, draft)["passed"])

    def test_workflow_rechecks_draft_before_approval(self) -> None:
        store = self.root / "tasks.json"
        draft_path = self.root / "pi.json"
        draft_path.write_text(json.dumps(self.valid_draft()), encoding="utf-8")
        task = create_task(self.repo, store_path=store)
        analyze_task(task["task_id"], store_path=store)
        attached = attach_pi_draft(task["task_id"], draft_path, ["README.md"], store_path=store)
        self.assertTrue(attached["pi_draft_review"]["validation"]["passed"])
        # A modified draft must not keep its previously successful validation.
        draft = self.valid_draft()
        draft["claims"][0]["evidence_quote"] = "Requires Keras and TensorFlow."
        draft_path.write_text(json.dumps(draft), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Pi draft failed evidence validation"):
            approve_task(task["task_id"], "Reviewer", "Checked", store_path=store)
        draft_path.write_text(json.dumps(self.valid_draft()), encoding="utf-8")
        self.assertEqual(
            approve_task(task["task_id"], "Reviewer", "Checked", store_path=store)["state"],
            "ready_to_execute",
        )

    def test_workflow_blocks_command_truncation_before_approval(self) -> None:
        source = "THEANO_FLAGS=device=cpu python train.py --small"
        _, draft = self.command_draft(source, source)
        store = self.root / "tasks.json"
        draft_path = self.root / "pi.json"
        draft_path.write_text(json.dumps(draft), encoding="utf-8")
        task = create_task(self.repo, store_path=store)
        analyze_task(task["task_id"], store_path=store)
        self.assertTrue(attach_pi_draft(task["task_id"], draft_path, ["README.md"], store_path=store)["pi_draft_review"]["validation"]["passed"])
        draft["claims"][0]["value"] = "python train.py --small"
        draft_path.write_text(json.dumps(draft), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Pi draft failed evidence validation"):
            approve_task(task["task_id"], "Reviewer", "Checked", store_path=store)


if __name__ == "__main__":
    unittest.main()
