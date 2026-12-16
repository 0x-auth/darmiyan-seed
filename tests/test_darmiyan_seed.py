import os, subprocess, sys, tempfile, textwrap, unittest
SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "darmiyan_seed.py")

def sh(cwd, *a):
    p = subprocess.run([sys.executable, SEED, *a], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr

class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); subprocess.run(["git", "init", "-q", self.d])
        os.makedirs(os.path.join(self.d, "sub", "data"))
        open(os.path.join(self.d, "sub", "data", "x.csv"), "w").write("a\n1\n")
    def w(self, name, code):
        open(os.path.join(self.d, name), "w").write(textwrap.dedent(code))

    def test_folder_heal_kept_and_remembered(self):
        self.w("app.py", 'print(open("data/x.csv").read().count("\\n"), "rows")\n')
        rc, out = sh(self.d, sys.executable, "app.py")
        self.assertEqual(rc, 0); self.assertIn("2 rows", out); self.assertIn('"outcome": "kept"', out)
        rc, out = sh(self.d, sys.executable, "app.py")
        self.assertIn("momentum +0", out); self.assertNotIn("ERROR-OF", out)

    def test_uncovered_error_counts_as_progress(self):
        self.w("app.py", 'open("data/x.csv")\n{}["missing"]\n')
        rc, out = sh(self.d, sys.executable, "app.py")
        self.assertIn("got further", out); self.assertIn("KeyError", out)

    def test_harmful_heal_refused(self):
        self.w("seed_heals.py", '''
            def m(out): return "x" if "ZeroDivisionError" in out else None
            def a(c, st): return dict(st, env={"BREAK": "1"}), {}
            HEALS = [{"name": "bad", "match": m, "apply": a}]
        ''')
        self.w("app.py", 'import os\nif os.environ.get("BREAK"):\n    import nope_xyz\n1/0\n')
        rc, out = sh(self.d, sys.executable, "app.py")
        self.assertNotEqual(rc, 0); self.assertIn("anti-home", out)

    def test_ambiguous_file_not_guessed(self):
        os.makedirs(os.path.join(self.d, "other", "data"))
        open(os.path.join(self.d, "other", "data", "x.csv"), "w").write("b\n")
        self.w("app.py", 'open("data/x.csv")\n')
        rc, out = sh(self.d, sys.executable, "app.py")
        self.assertIn("no heal matches", out)

    def test_undo_restores(self):
        self.w("app.py", 'open("data/x.csv")\n')
        sh(self.d, sys.executable, "app.py")
        rc, out = sh(self.d, "--undo"); self.assertIn("undone", out)
        rc, out = sh(self.d, "--status"); self.assertIn("run as given", out)

    def test_momentum_when_worse(self):
        self.w("app.py", 'print("ok")\n'); sh(self.d, sys.executable, "app.py")
        self.w("app.py", '1/0\n'); rc, out = sh(self.d, sys.executable, "app.py")
        self.assertIn("momentum +1", out)

    def test_never_edits_tracked_files(self):
        self.w("app.py", 'open("data/x.csv")\n')
        subprocess.run(["git", "-C", self.d, "add", "-A"]); subprocess.run(["git", "-C", self.d, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "x"])
        sh(self.d, sys.executable, "app.py")
        st = subprocess.run(["git", "-C", self.d, "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True).stdout
        self.assertEqual(st, "")

if __name__ == "__main__":
    unittest.main()
