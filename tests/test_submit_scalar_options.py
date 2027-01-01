"""CLI batches share metadata; repeated scalar flags must fail before any work."""

import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch


def _cli():
    path = Path(__file__).resolve().parents[1] / "scripts" / "cyborg_anthropologist.py"
    spec = importlib.util.spec_from_file_location("submit_cli_fixture", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SubmitScalarOptionsTest(unittest.TestCase):
    def setUp(self):
        self.cli = _cli()

    def test_conflicting_scalar_flags_fail_before_dispatch(self):
        for option, first, second in (
            ("--arena", "elites", "grassroots"),
            ("--lang", "", "sv"),
            ("--region", "", "region-b"),
            ("--kind", "web_page", "article"),
            ("--earliest", "2020-01-01", "2021-01-01"),
            ("--discovered-by", "synthetic-a", "synthetic-b"),
        ):
            for apply in ([], ["--apply"]):
                with self.subTest(option=option, apply=apply):
                    with patch.object(self.cli, "_cmd_submit") as submit:
                        error = io.StringIO()
                        with contextlib.redirect_stderr(error):
                            with self.assertRaises(SystemExit) as exc:
                                self.cli.main([
                                    "submit", "--url", "https://example.invalid/a",
                                    option, first, "--url", "https://example.invalid/b",
                                    f"{option}={second}", *apply,
                                ])
                        self.assertEqual(exc.exception.code, 2)
                        self.assertIn("same metadata", error.getvalue())
                        submit.assert_not_called()

    def test_equal_repeated_scalar_flags_also_refused(self):
        with patch.object(self.cli, "_cmd_submit") as submit:
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    self.cli.main([
                        "submit", "--url", "https://example.invalid/a",
                        "--lang", "fi", "--lang", "fi", "--apply",
                    ])
            submit.assert_not_called()

    def test_homogeneous_batch_and_separate_submissions(self):
        with patch.object(self.cli, "_cmd_submit", return_value=0) as submit:
            base = ["submit", "--url", "https://example.invalid/a"]
            self.assertEqual(self.cli.main([
                *base, "--lang", "fi", "--url", "https://example.invalid/b",
                "--arena", "elites",
            ]), 0)
            first = submit.call_args.args[0]
            self.assertEqual(first.url, [
                "https://example.invalid/a", "https://example.invalid/b",
            ])
            self.assertEqual((first.lang, first.arena), ("fi", "elites"))
            self.assertEqual(self.cli.main([*base, "--lang", "sv"]), 0)
            self.assertEqual(submit.call_args.args[0].lang, "sv")
            self.assertEqual(self.cli.main(base), 0)
            self.assertEqual(submit.call_args.args[0].lang, "")


if __name__ == "__main__":
    unittest.main()
