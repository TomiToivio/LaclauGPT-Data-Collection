"""Check the researcher-facing diagnostics without a provider or database."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from tools.verify_contracts import main


class FixtureInputTest(unittest.TestCase):
    def test_bad_inputs_stop_before_contract_checks(self) -> None:
        cases = [
            (None, "not found"),
            (b"", "invalid JSON at line 1"),
            (b"[]", "JSON object"),
            (b"{}", "source_url"),
            (b'{"source_url": "  "}', "source_url"),
            (b"\xff", "UTF-8"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "record.json"
            for data, message in cases:
                with self.subTest(data=data):
                    if data is not None:
                        path.write_bytes(data)
                    output = io.StringIO()
                    with redirect_stdout(output):
                        status = main(["--fixture", str(path)])
                    self.assertEqual(status, 1)
                    self.assertIn(message, output.getvalue())
