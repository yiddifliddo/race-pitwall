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
                            ("sherpa-onnx-Apache-2.0.txt", "Apache License"), ("onnxruntime-MIT.txt", "MIT License"),
                            ("onnxruntime-ThirdPartyNotices.txt", "THIRD PARTY SOFTWARE NOTICES AND INFORMATION"),
                            ("espeak-ng-Unicode-data.txt", "UNICODE DATA IN ESPEAK-NG"),
                            ("MIT-and-BSD-components.txt", "MIT AND BSD NOTICES")):
            text = (PACKAGING / "licences" / name).read_text(encoding="utf-8")
            self.assertIn(first, text[:200], name)
            self.assertIn(name, notices)
        # The whole licences folder is copied, so every file in it goes into the zip.
        self.assertIn('Copy-Item (Join-Path $PSScriptRoot "licences") (Join-Path $app "licences") -Recurse', self.build)

    def test_onnx_runtimes_own_notices_match_the_dll(self):
        # The notices are ONNX Runtime's own file for the version sherpa-onnx 1.13.8 ships (1.28.2).
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        ort = (PACKAGING / "licences" / "onnxruntime-ThirdPartyNotices.txt").read_text(encoding="utf-8")
        self.assertIn("ONNX Runtime 1.28.2", notices)
        self.assertIn("https://github.com/microsoft/onnxruntime/blob/v1.28.2/ThirdPartyNotices.txt", notices)
        self.assertNotIn("onnxruntime/blob/main/", notices)
        for part in ("protocolbuffers/protobuf", "google/re2", "abseil-cpp", "google/flatbuffers", "Eigen",
                     "pytorch/cpuinfo", "dcleblanc/SafeInt", "Microsoft GSL", "Mozilla Public License"):
            self.assertIn(part, ort)
        dll = ROOT / ".venv-voice" / "Lib" / "site-packages" / "sherpa_onnx" / "lib" / "onnxruntime.dll"
        if dll.exists():
            # The version is in the DLL's version resource, stored as UTF-16 text.
            self.assertIn("1.28.2".encode("utf-16-le"), dll.read_bytes(), "onnxruntime.dll is not 1.28.2")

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
        # Built into sherpa-onnx's engine (_sherpa_onnx.pyd), as sherpa-onnx 1.13.8's cmake\ files fetch them.
        for name in ("OpenFst 1.8.5", "kaldifst 1.8.0", "kaldi-decoder 0.3.0", "kaldi-native-fbank",
                     "simple-sentencepiece", "Eigen 5.0.1", "uni-algo"):
            self.assertIn(name, notices)
        for name in ("piper-phonemize", "nlohmann/json 3.12.0", "pybind11 3.0.0", "KISS FFT", "hclust-cpp"):
            self.assertIn(name, notices)
            self.assertIn(name, notes)
        # sherpa-onnx 1.13.8 has no cppjieba.
        self.assertNotIn("cppjieba", notices)
        self.assertNotIn("cppjieba", notes)
        # Inside onnxruntime.dll (ONNX Runtime's own third-party list).
        for name in ("Abseil", "ONNX 1.22.0", "Protocol Buffers", "RE2", "FlatBuffers", "Eigen", "MPL-2.0",
                     "cpuinfo", "SafeInt", "GSL", "onnxruntime-ThirdPartyNotices.txt"):
            self.assertIn(name, notices)
        for name in ("Protocol Buffers", "RE2", "cpuinfo", "SafeInt", "GSL", "mpdecimal"):
            self.assertIn(name, notes)
        # Each MIT or BSD part's copyright line, word for word as upstream writes it, in both files.
        for line in ("Copyright (c) 2023 Michael Hansen", "Copyright (c) 2013-2025 Niels Lohmann",
                     "Copyright (c) 2003-2010 Mark Borgerding . All rights reserved.",
                     "Copyright 2008 Google Inc.  All rights reserved.",
                     "Copyright (c) 2018 Microsoft", "Copyright (c) 2015 Microsoft Corporation. All",
                     "Copyright (C) 2010-2012", "Copyright (c) 2008-2024 Stefan Krah. All",
                     "Copyright 2005-2026 Google LLC.", "Copyright (c) 2016 Wenzel Jakob",
                     "© 2011 Daniel Müllner", "© 2018 Christoph Dalitz"):
            self.assertIn(line, notices)
        for line in ("Copyright (c) 2023 Michael Hansen", "Copyright (c) 2013-2025 Niels Lohmann",
                     "Copyright (c) 2016 Wenzel Jakob <wenzel.jakob@epfl.ch>, All rights reserved.",
                     "Copyright (c) 2003-2010 Mark Borgerding . All rights reserved.",
                     "© 2011 Daniel Müllner", "© 2018 Christoph Dalitz",
                     "Copyright 2008 Google Inc.  All rights reserved.",
                     "Copyright (c) 2009 The RE2 Authors. All rights reserved.",
                     "Copyright (c) 2019 Google LLC", "Copyright (C) 2010-2012 Marat Dukhan",
                     "Copyright (c) 2018 Microsoft", "Copyright (c) 2015 Microsoft Corporation. All rights reserved.",
                     "Copyright (c) 2008-2024 Stefan Krah. All rights reserved."):
            self.assertIn(line, notes)
        # Each licence in its own words: Google's BSD texts name Google, mpdecimal's says "THE AUTHOR".
        for text in ("Permission is hereby granted", "Neither the name of Google Inc. nor the names of its",
                     "THIS SOFTWARE IS PROVIDED BY THE AUTHOR AND CONTRIBUTORS"):
            self.assertIn(text, notes)
        # Python, from the Python that built it, with bzip2, libffi and OpenSSL; and what else is in Python.
        for name in ("python-LICENSE.txt", "bzip2", "libffi", "OpenSSL", "mpdecimal 4.0.0", "XZ Utils 5.2.5",
                     "zlib 1.3.1", "PyInstaller"):
            self.assertIn(name, notices)
        self.assertNotIn("0BSD", notices)          # XZ Utils 5.2.5's liblzma is public domain
        self.assertIn('"LICENSE.txt") (Join-Path $app "licences\\python-LICENSE.txt")', self.build)
        self.assertIn("MIT-and-BSD-components.txt", notices)

    def test_the_gpl_source_is_findable(self):
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        gpl = notices[notices.index("RaceEngineerVoice.exe AND THE GPL"):notices.index("ONNX Runtime 1.28.2 (inside")]
        # Directions to the source, GPL-3 section 6(d) style: the project at the release's tag, and each part
        # at its exact version. No written offer.
        for text in ("https://github.com/yiddifliddo/race-pitwall/tree/v<version>", "the tag matching version.txt",
                     "https://github.com/yiddifliddo/race-pitwall/releases", "voice_helper.py", "voice.py",
                     "packaging\\build.ps1", "packaging\\pyi_run.py", "tools\\voice_convert.py",
                     "tools\\setup_voice.py",
                     "https://github.com/k2-fsa/sherpa-onnx/tree/v1.13.8",
                     "https://github.com/csukuangfj/espeak-ng/tree/ed530aa113046142eb5115cf2fc9157854d0ffe1",
                     "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/espeak-ng-data.tar.bz2",
                     "https://github.com/microsoft/onnxruntime/tree/v1.28.2"):
            self.assertIn(text, gpl)
        for text in ("Written offer", "written offer", "three years"):
            self.assertNotIn(text, notices)
        # The espeak-ng commit is the one sherpa-onnx 1.13.8 builds, and the data is the archive the set-up checks.
        self.assertIn("espeak-ng/archive/ed530aa113046142eb5115cf2fc9157854d0ffe1.zip", notices)
        setup = (ROOT / "tools" / "setup_voice.py").read_text(encoding="utf-8")
        sha = re.search(r'"espeak-ng-data\.tar\.bz2": \(ESPEAK, "([0-9a-f]{64})"\)', setup).group(1)
        self.assertIn(sha, gpl)
        # The repository in the notices is the one the tester is already pointed at.
        self.assertIn("https://github.com/yiddifliddo/race-pitwall/", (PACKAGING / "READ ME.txt").read_text(encoding="utf-8"))

    def test_the_notices_go_in_every_build(self):
        # Python and PyInstaller are inside RaceEngineer.exe too, so -NoVoice builds carry the notices.
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        # The header says what RaceEngineer.exe does carry (Python, PyInstaller) as well as what it does not.
        header = notices[:notices.index("The engineer's voice is a separate program")]
        self.assertIn("PYTHON AND PYINSTALLER", header)
        self.assertIn("It carries none of the voice parts", header)
        self.assertNotIn("nothing listed below", notices)
        self.assertNotIn("none of the voice parts listed below", notices)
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
                     PACKAGING / "pyi_run.py", ROOT / "tools" / "setup_voice.py", ROOT / "tools" / "voice_convert.py",
                     *sorted((PACKAGING / "licences").iterdir())]:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:\\Users\\", path.name)
            self.assertNotRegex(text, r"192\.168\.2\.", path.name)


if __name__ == "__main__":
    unittest.main()
