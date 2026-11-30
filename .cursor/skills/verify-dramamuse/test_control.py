"""Offline harness boundary checks; never execute a production interpreter."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class ProductionVenv(unittest.TestCase):
    def test_refuses_production_venv_before_launch_or_reexec(self):
        helper = Path(__file__).with_name('control-dramamuse')
        with tempfile.TemporaryDirectory(prefix='dramamuse-control-test-') as temp:
            root = Path(temp)
            target = root / '.cursor/skills/verify-dramamuse/control-dramamuse'
            target.parent.mkdir(parents=True)
            shutil.copy2(helper, target)
            for prefix in ('/projetos/dramaMuse-prod', '/projetos/dramaMuse-dados',
                           '/projetos/dramaMuse-prod.releases/release-KDYCC1Pp',
                           '/projetos/dramaMuse'):
                venv = root / '.venv'
                venv.symlink_to(prefix + '/.venv', target_is_directory=True)
                for command in ('launch', 'doctor', 'verificar', 'publish-plan', 'cleanup'):
                    with self.subTest(prefix=prefix, command=command):
                        result = subprocess.run(
                            [sys.executable, str(target), command], capture_output=True,
                            text=True, env={'PATH': os.defpath}, check=False)
                        self.assertEqual(result.returncode, 2)
                        report = json.loads(result.stdout)
                        self.assertFalse(report['ok'])
                        self.assertIn('recuso', report['error'])
                        self.assertIn('fora deste checkout', report['error'])
                venv.unlink()
            # Also reject a venv whose interpreter alone points into production.
            (root / '.venv/bin').mkdir(parents=True)
            (root / '.venv/bin/python').symlink_to('/projetos/dramaMuse-prod/__verification_guard_missing__/.venv/bin/python')
            for command in ('doctor', 'launch'):
                result = subprocess.run([sys.executable, str(target), command],
                                        capture_output=True, text=True, env={'PATH': os.defpath})
                self.assertEqual(result.returncode, 2)
                self.assertIn('recuso', json.loads(result.stdout)['error'])


    def test_existing_external_venv_is_never_executed(self):
        helper = Path(__file__).with_name("control-dramamuse")
        with tempfile.TemporaryDirectory(prefix="dramamuse-control-test-") as temp:
            base = Path(temp)
            root = base / "checkout"
            target = root / ".cursor/skills/verify-dramamuse/control-dramamuse"
            target.parent.mkdir(parents=True)
            shutil.copy2(helper, target)
            external = base / "external"
            (external / "bin").mkdir(parents=True)
            marker = base / "executed"
            interpreter = external / "bin/python"
            interpreter.write_text("#!/bin/sh\ntouch " + str(marker) + "\nexit 99\n")
            interpreter.chmod(0o755)
            link = root / ".venv"
            link.symlink_to(external, target_is_directory=True)
            for command in ("launch", "doctor", "verificar", "publish-plan", "cleanup"):
                with self.subTest(command=command):
                    result = subprocess.run([sys.executable, str(target), command],
                                            capture_output=True, text=True,
                                            env={"PATH": os.defpath}, check=False)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("fora deste checkout", json.loads(result.stdout)["error"])
                    self.assertFalse(marker.exists())
                    self.assertEqual(link.readlink(), external)


class InheritedPythonPath(unittest.TestCase):
    def test_doctor_ignores_pythonpath_pointing_at_another_interpreter(self):
        helper = Path(__file__).with_name("control-dramamuse")
        root = helper.resolve().parents[3]
        venv_py = root / ".venv" / "bin" / "python"
        interpreters = [sys.executable]
        if venv_py.is_file() and str(venv_py) not in interpreters:
            interpreters.append(str(venv_py))
        system_py = shutil.which("python3")
        if system_py and system_py not in interpreters:
            interpreters.append(system_py)
        with tempfile.TemporaryDirectory(prefix="dramamuse-control-path-") as temp:
            poison = Path(temp)
            # Um PIL de outro interpretador na frente do venv quebra o import
            # do app; o harness nao pode herdar esse PYTHONPATH nem via re-exec
            # nem rodando direto em .venv/bin/python.
            (poison / "PIL.py").write_text(
                "raise ImportError('poisoned PYTHONPATH')\n", encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": str(poison)}
            for interpreter in interpreters:
                with self.subTest(interpreter=interpreter):
                    result = subprocess.run(
                        [interpreter, str(helper), "doctor"],
                        capture_output=True, text=True, env=env, check=False,
                    )
                    report = json.loads(result.stdout)
                    self.assertTrue(report["importable"], report.get("error"))
                    self.assertNotIn("poisoned PYTHONPATH", result.stderr)


if __name__ == '__main__':
    unittest.main()
