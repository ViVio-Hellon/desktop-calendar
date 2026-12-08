"""packaging/ のビルド補助（zip 作成・版数確認・spec・README.txt）のテスト。

packaging/ はパッケージではない（PyPI の packaging と名前がぶつかる）ので、ファイルから読み込む。
"""
from __future__ import annotations

import contextlib
import gc
import importlib.util
import io
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import desktop_calendar

REPO = Path(__file__).resolve().parents[1]
PACKAGING = REPO / "packaging"
BOM = b"\xef\xbb\xbf"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_pkg_{name}", PACKAGING / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_script(name: str, *args: str) -> subprocess.CompletedProcess:
    # Windows の capture_output は読み取り用スレッドを使う。前のテストの Tk の残骸が
    # そのスレッドで回収されると Tcl が落ちる（Tcl_AsyncDelete）ので、先に回収する。
    gc.collect()
    return subprocess.run([sys.executable, str(PACKAGING / f"{name}.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", cwd=REPO)


class MakeZipTest(unittest.TestCase):
    def setUp(self) -> None:
        self.make_zip = _load("make_zip").make_zip
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.dist = self.tmp / "dist" / "DesktopCalendar"
        (self.dist / "_internal").mkdir(parents=True)
        (self.dist / "DesktopCalendar.exe").write_bytes(b"")
        (self.dist / "_internal" / "base_library.zip").write_bytes(b"")
        self.readme = self.tmp / "README.txt"
        self.readme.write_bytes(BOM + "説明".encode("utf-8"))
        self.out = self.tmp / "out"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _names(self, path: Path) -> list[str]:
        with zipfile.ZipFile(path) as zf:
            return zf.namelist()

    def test_zip_layout(self) -> None:
        path = self.make_zip(self.dist, self.readme, self.out, "0.1.0")
        self.assertEqual(path, self.out / "DesktopCalendar-0.1.0.zip")
        self.assertTrue(path.is_file())
        self.assertEqual(sorted(self._names(path)), [
            "DesktopCalendar/DesktopCalendar.exe",
            "DesktopCalendar/README.txt",
            "DesktopCalendar/_internal/base_library.zip",
        ])
        with zipfile.ZipFile(path) as zf:
            self.assertEqual(zf.read("DesktopCalendar/README.txt"), self.readme.read_bytes())

    def test_zip_member_names_ascii(self) -> None:
        path = self.make_zip(self.dist, self.readme, self.out, "0.1.0")
        for name in self._names(path):
            self.assertTrue(name.isascii(), name)

    def test_zip_missing_exe(self) -> None:
        (self.dist / "DesktopCalendar.exe").unlink()
        with self.assertRaises(FileNotFoundError):
            self.make_zip(self.dist, self.readme, self.out, "0.1.0")
        self.assertFalse((self.out / "DesktopCalendar-0.1.0.zip").exists())

    def test_cli_uses_repo_version(self) -> None:
        result = _run_script("make_zip", str(self.dist), str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.out / f"DesktopCalendar-{desktop_calendar.__version__}.zip"
        self.assertTrue(path.is_file())
        self.assertIn("DesktopCalendar/README.txt", self._names(path))


class ReadmeTest(unittest.TestCase):
    def test_readme_bom_and_content(self) -> None:
        data = (PACKAGING / "README.txt").read_bytes()
        self.assertTrue(data.startswith(BOM))
        text = data[len(BOM):].decode("utf-8")
        for phrase in ("%LOCALAPPDATA%\\Programs\\DesktopCalendar",
                       "%LOCALAPPDATA%\\DesktopCalendar", "詳細情報", "フォルダごと"):
            self.assertIn(phrase, text)


class CheckVersionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load("check_version")

    def test_read_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            init_py = Path(tmp) / "__init__.py"
            init_py.write_text('"""doc"""\n__version__ = "1.2.3"\n', encoding="utf-8")
            self.assertEqual(self.mod.read_version(init_py), "1.2.3")
        real = REPO / "src" / "desktop_calendar" / "__init__.py"
        self.assertEqual(self.mod.read_version(real), desktop_calendar.__version__)

    def test_check_tag(self) -> None:
        self.assertIsNone(self.mod.check_tag("v0.1.0", "0.1.0"))
        for tag in ("v0.1.1", "0.1.0"):
            err = io.StringIO()
            with self.subTest(tag=tag), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    self.mod.check_tag(tag, "0.1.0")
                self.assertEqual(cm.exception.code, 1)
                self.assertIn(tag, err.getvalue())
                self.assertIn("0.1.0", err.getvalue())

    def test_cli(self) -> None:
        version = desktop_calendar.__version__
        printed = _run_script("check_version", "--print")
        self.assertEqual((printed.returncode, printed.stdout.strip()), (0, version))
        self.assertEqual(_run_script("check_version", f"v{version}").returncode, 0)
        wrong = _run_script("check_version", f"v{version}.9")
        self.assertEqual(wrong.returncode, 1)
        self.assertIn(f"v{version}.9", wrong.stderr)


class SpecTest(unittest.TestCase):
    def test_spec_mentions_required_settings(self) -> None:
        text = (PACKAGING / "DesktopCalendar.spec").read_text(encoding="utf-8")
        for needle in ("run.pyw", "assets", "app.ico", "DesktopCalendar", "console=False",
                       "COLLECT(", "exclude_binaries=True"):
            self.assertIn(needle, text)
        # onedir: a.binaries は COLLECT に渡し、EXE には渡さない（onefile の書き方でない）
        exe_call = text[text.index("EXE("):text.index("COLLECT(")]
        self.assertNotIn("a.binaries", exe_call)
        self.assertIn("a.binaries", text[text.index("COLLECT("):])


class RequirementsBuildTest(unittest.TestCase):
    def _entries(self) -> list[str]:
        text = (PACKAGING / "requirements-build.txt").read_text(encoding="utf-8")
        body = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        return [e.strip() for e in body.replace("\\\n", " ").splitlines() if e.strip()]

    def test_requirements_build_pinned_with_hashes(self) -> None:
        """全部品を版とハッシュで固定（ビルドに使う部品の差し替えを防ぐ）。"""
        entries = self._entries()
        self.assertTrue(entries)
        for e in entries:
            self.assertRegex(e, r"^[a-z0-9][a-z0-9._-]*==[0-9][0-9A-Za-z.]*\s+--hash=sha256:[0-9a-f]{64}$")
        names = {e.split("==")[0] for e in entries}
        self.assertTrue(any(e.startswith("pyinstaller==6.") for e in entries))
        # PyInstaller が Windows で使う部品が漏れなくあること（--require-hashes は漏れを失敗にする）
        self.assertLessEqual({"altgraph", "packaging", "pefile", "pyinstaller-hooks-contrib",
                              "pywin32-ctypes", "setuptools"}, names)

    def test_workflows_install_with_hashes_and_pin_actions(self) -> None:
        wf = REPO / ".github" / "workflows"
        for name in ("release.yml", "test.yml"):
            text = (wf / name).read_text(encoding="utf-8")
            for m in re.finditer(r"uses:\s*(\S+)", text):
                self.assertRegex(m.group(1), r"@[0-9a-f]{40}$", f"{name}: {m.group(1)}")
        release = (wf / "release.yml").read_text(encoding="utf-8")
        self.assertIn("--require-hashes", release)


class SmokeScriptTest(unittest.TestCase):
    """pwsh が無い環境でも確かめられる範囲（実行は Windows の Actions で行う）。"""

    def test_smoke_script_basics(self) -> None:
        data = (PACKAGING / "smoke_test.ps1").read_bytes()
        # Windows PowerShell 5.1 でも日本語を正しく読めるよう BOM 付き
        self.assertTrue(data.startswith(BOM))
        text = data[len(BOM):].decode("utf-8")
        for needle in ("$Exe", "$Version", "DESKTOP_CALENDAR_HOME", "RUNNER_TEMP",
                       "dc-smoke-テスト-", "calendar.db", "app.log", "start (version",
                       "Stop-Process", "exit 1"):
            self.assertIn(needle, text)
        self.assertTrue(re.search(r"(?im)^\s*param\s*\(", text))
        # Actions のログで日本語が化けないよう出力を UTF-8 にする
        self.assertIn("[Console]::OutputEncoding", text)
        self.assertIn("$OutputEncoding", text)


class ReleaseWorkflowTest(unittest.TestCase):
    """PyYAML なしの文字列チェック（実行は GitHub Actions で行う）。"""

    def setUp(self) -> None:
        self.text = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.publish_at = self.text.index("\n  publish:\n")

    def test_contents_write_only_in_publish_job(self) -> None:
        self.assertRegex(self.text.split("\njobs:")[0], r"(?m)^permissions:\n  contents: read$")
        self.assertEqual(self.text.count("contents: write"), 1)
        self.assertGreater(self.text.index("contents: write"), self.publish_at)

    def test_release_steps_only_for_tag_push(self) -> None:
        cond = "github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')"
        self.assertEqual(self.text.count(cond), 2)  # 版数チェックの step と publish ジョブ
        publish = self.text[self.publish_at:]
        self.assertIn(cond, publish.split("steps:")[0])
        self.assertIn("gh release create", publish)
        self.assertNotIn("gh release", self.text[:self.publish_at])


if __name__ == "__main__":
    unittest.main()
