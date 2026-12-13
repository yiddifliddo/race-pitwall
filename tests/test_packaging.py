"""The tester package: what packaging/build.ps1 leaves out and puts in, and what the tester is told."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"


class PackagingTests(unittest.TestCase):
    def test_the_claude_link_is_never_bundled(self):
        build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("--exclude-module anthropic", build)

    def test_known_limits_name_every_class_not_yet_seen(self):
        text = (PACKAGING / "READ ME.txt").read_text(encoding="utf-8")
        limits = text[text.index("KNOWN LIMITS"):]
        for cls in ("Hypercar", "LMP2", "LMP3", "GTE"):
            self.assertIn(cls, limits)


class VoicePackagingTests(unittest.TestCase):
    """The Piper voice goes in as a separate program, RaceEngineerVoice.exe, with its credits."""

    def setUp(self):
        self.build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")

    def pyinstaller_call(self, script):
        start = self.build.index(f" {script} --name ")
        return self.build[start:self.build.index("if ($LASTEXITCODE", start)]

    def test_the_main_exe_stays_standard_library_only(self):
        main = self.pyinstaller_call("run.py")
        for module in ("sherpa_onnx", "onnx", "numpy", "anthropic"):
            self.assertIn(f"--exclude-module {module}", main)
        self.assertIn("--name RaceEngineer ", main)

    def test_the_voice_is_its_own_exe_in_the_voice_folder(self):
        helper = self.pyinstaller_call(r"race_engineer\voice_helper.py")
        self.assertIn("--name RaceEngineerVoice", helper)
        self.assertIn("--collect-binaries sherpa_onnx", helper)
        self.assertIn("--exclude-module onnx", helper)          # build-time conversion only
        self.assertIn('Join-Path $app "voice"', self.build)
        self.assertIn("en_GB-vctk-medium", self.build)
        self.assertIn("-NoVoice", self.build)
        # Checked in dry-run before zipping: a WAV is written, nothing is played.
        self.assertIn("RACE_ENGINEER_VOICE_DRYRUN", self.build)
        self.assertIn("did not make its check line", self.build)

    def test_credits_and_licences_go_in_the_zip(self):
        self.assertIn("THIRD-PARTY-NOTICES.txt", self.build)
        self.assertIn('"licences"', self.build)
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        for text in ("VCTK", "CC BY 4.0", "https://doi.org/10.7488/ds/2645", "https://datashare.ed.ac.uk/handle/10283/3443",
                     "Hi-Fi TTS", "https://www.openslr.org/109/", "MODEL_CARD", "sherpa-onnx", "Apache License 2.0",
                     "espeak-ng", "GPL-3.0", "https://github.com/espeak-ng/espeak-ng", "ONNX Runtime", "MIT",
                     "COMMERCIAL_USE.md"):
            self.assertIn(text, notices)
        for name, first in (("espeak-ng-GPL-3.0.txt", "GNU GENERAL PUBLIC LICENSE"),
                            ("sherpa-onnx-Apache-2.0.txt", "Apache License"), ("onnxruntime-MIT.txt", "MIT License")):
            text = (PACKAGING / "licences" / name).read_text(encoding="utf-8")
            self.assertIn(first, text[:200], name)
            self.assertIn(name, notices)

    def test_the_voice_exe_packs_the_venvs_own_sherpa_onnx(self):
        # The build PC's PyInstaller is borrowed by adding its folder AFTER .venv-voice's packages:
        # PYTHONPATH would put it first, so another sherpa-onnx (or numpy) there could be packed.
        self.assertNotIn("$env:PYTHONPATH", self.build)
        self.assertNotIn("Env:\\PYTHONPATH", self.build)
        self.assertIn('pyi_run.py") $pyiHome race_engineer\\voice_helper.py', self.build)
        runner = (PACKAGING / "pyi_run.py").read_text(encoding="utf-8")
        self.assertIn("sys.path.append(sys.argv[1])", runner)
        self.assertNotIn("sys.path.insert", runner)
        # ... and the packed helper is checked to run sherpa-onnx 1.13.8 (it says so when ready).
        self.assertIn('"engine": "sherpa-onnx 1.13.8"', self.build)
        helper = (ROOT / "race_engineer" / "voice_helper.py").read_text(encoding="utf-8")
        self.assertIn('"engine": synth.engine', helper)

    def test_every_part_inside_the_programs_is_credited(self):
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        notes = (PACKAGING / "licences" / "MIT-and-BSD-components.txt").read_text(encoding="utf-8")
        # Built into sherpa-onnx's engine (_sherpa_onnx.pyd).
        for name in ("OpenFst", "kaldifst", "kaldi-decoder", "simple-sentencepiece"):
            self.assertIn(name, notices)
        for name in ("piper-phonemize", "cppjieba", "nlohmann/json", "pybind11"):
            self.assertIn(name, notices)
            self.assertIn(name, notes)
        # Inside onnxruntime.dll (ONNX Runtime's own third-party list).
        for name in ("Abseil", "Protocol Buffers", "RE2", "FlatBuffers", "Eigen", "MPL-2.0", "cpuinfo",
                     "SafeInt", "GSL", "ThirdPartyNotices.txt"):
            self.assertIn(name, notices)
        for name in ("Protocol Buffers", "RE2", "cpuinfo", "SafeInt", "GSL", "mpdecimal"):
            self.assertIn(name, notes)
        for text in ("Permission is hereby granted", "BSD 3-CLAUSE", "BSD 2-CLAUSE",
                     "Neither the name of the copyright holder"):
            self.assertIn(text, notes)
        # Python, from the Python that built it, with bzip2, libffi and OpenSSL; and what else is in Python.
        for name in ("python-LICENSE.txt", "bzip2", "libffi", "OpenSSL", "mpdecimal", "XZ Utils", "PyInstaller"):
            self.assertIn(name, notices)
        self.assertIn('"LICENSE.txt") (Join-Path $app "licences\\python-LICENSE.txt")', self.build)
        self.assertIn("MIT-and-BSD-components.txt", notices)

    def test_the_gpl_source_is_findable(self):
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        gpl = notices[notices.index("RaceEngineerVoice.exe AND THE GPL"):notices.index("ONNX Runtime (inside")]
        for text in ("https://github.com/yiddifliddo/race-pitwall", "voice_helper.py", "voice.py",
                     "packaging\\build.ps1", "tools\\voice_convert.py", "tools\\setup_voice.py",
                     "three years", "https://github.com/yiddifliddo/race-pitwall/issues",
                     "https://github.com/k2-fsa/sherpa-onnx/tree/v1.13.8"):
            self.assertIn(text, gpl)
        # The repository in the notices is the one the tester is already pointed at.
        self.assertIn("https://github.com/yiddifliddo/race-pitwall/", (PACKAGING / "READ ME.txt").read_text(encoding="utf-8"))

    def test_the_notices_go_in_every_build(self):
        # Python and PyInstaller are inside RaceEngineer.exe too, so -NoVoice builds carry the notices.
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        self.assertIn("It contains none of the voice parts listed below", notices[:400])
        self.assertNotIn("It contains nothing listed below", notices)
        copy = self.build.index('Copy-Item (Join-Path $PSScriptRoot "THIRD-PARTY-NOTICES.txt") $app')
        block = self.build[:copy]
        self.assertEqual(block.count("{"), block.count("}"), "the notices are copied inside an if block")

    def test_the_tester_is_told_about_the_voice(self):
        text = " ".join((PACKAGING / "READ ME.txt").read_text(encoding="utf-8").split())
        for words in ("THE VOICE", "voice\\ folder", "about 90 MB", "THIRD-PARTY-NOTICES.txt", "licences folder",
                      "--voice-engine windows", "--voice-speed", "Windows voice says the calls instead"):
            self.assertIn(words, text)

    def test_the_voice_is_never_committed(self):
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for entry in (".venv-voice/", "voices/", "settings.json"):
            self.assertIn(entry, ignore)

    def test_the_setup_downloads_only_from_the_agreed_places(self):
        setup = (ROOT / "tools" / "setup_voice.py").read_text(encoding="utf-8")
        self.assertIn('"sherpa-onnx==1.13.8"', setup)
        # Every package pinned exactly, so the build-time conversion is the same every time.
        packages = re.search(r"PACKAGES = \[(.*?)\]", setup, re.S).group(1)
        names = re.findall(r'"([^"]+)"', packages)
        self.assertIn("onnx==1.23.2", names)
        for spec in names:
            self.assertRegex(spec, r"^[A-Za-z0-9_.-]+==[0-9.]+$", spec)
        for url in re.findall(r'https://[^"\s]+', setup):
            self.assertTrue(url.startswith(("https://huggingface.co/rhasspy/piper-voices/",
                                            "https://github.com/k2-fsa/sherpa-onnx/")), url)
        self.assertIn('filter="data"', setup)                    # archives are unpacked safely
        self.assertEqual(len(re.findall(r'"[0-9a-f]{64}"', setup)), 4)   # every download is checked

    def test_no_personal_paths_in_what_ships(self):
        for path in [PACKAGING / "build.ps1", PACKAGING / "THIRD-PARTY-NOTICES.txt", PACKAGING / "READ ME.txt",
                     PACKAGING / "pyi_run.py", PACKAGING / "licences" / "MIT-and-BSD-components.txt",
                     ROOT / "tools" / "setup_voice.py", ROOT / "tools" / "voice_convert.py"]:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:\\Users\\", path.name)


if __name__ == "__main__":
    unittest.main()
