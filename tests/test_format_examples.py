from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class FormatExamplesTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required for JavaScript tests")
    def test_selector_and_copy_behavior(self):
        subprocess.run(
            ["node", "--test", "tests/js/test_format_examples.js"],
            cwd=ROOT,
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
