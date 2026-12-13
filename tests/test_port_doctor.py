import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from qnx_port_doctor import generate, main, scan  # noqa: E402

LINUXY = '#include <sys/epoll.h>\nint main(void){return epoll_create1(0);}\n'
QNXY = '#include <sys/neutrino.h>\nint main(void){return MsgReceive(0,0,0,0);}\n'


class ScanTest(unittest.TestCase):
    def make(self, files):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        for name, content in files.items():
            (root / name).write_text(content)
        self.addCleanup(td.cleanup)
        return root

    def test_linux_blockers_detected(self):
        rep = scan(self.make({"main.c": LINUXY}))
        self.assertEqual(rep.verdict, "blocked")
        self.assertTrue(any(f.severity == "blocker" for f in rep.findings))

    def test_qnx_signals_raise_score(self):
        rep = scan(self.make({"main.c": QNXY, "LICENSE": "MIT", "README.md": "x"}))
        self.assertIn("qnx-msgpass", rep.qnx_signals)
        self.assertGreater(rep.score, 80)

    def test_generate_writes_artefacts_once(self):
        root = self.make({"main.c": QNXY})
        written = generate(root, "demo")
        self.assertEqual(len(written), 4)
        self.assertIn("qcc", (root / "Makefile.qnx").read_text())
        self.assertEqual(generate(root, "demo"), [])  # idempotent

    def test_cli_fail_on_blocker(self):
        root = self.make({"main.c": LINUXY})
        self.assertEqual(main(["scan", str(root), "--fail-on-blocker"]), 2)
        self.assertEqual(main(["scan", str(root), "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
