"""The tester package: what packaging/build.ps1 leaves out and puts in, and what the tester is told."""
import importlib.metadata
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"


def load_claude_packages():
    spec = importlib.util.spec_from_file_location("claude_packages", PACKAGING / "claude_packages.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pyinstaller_call(build: str, script: str) -> str:
    start = build.index(f" {script} --name ")
    return build[start:build.index("if ($LASTEXITCODE", start)]


class PackagingTests(unittest.TestCase):
    def test_known_limits_name_every_class_not_yet_seen(self):
        text = (PACKAGING / "READ ME.txt").read_text(encoding="utf-8")
        limits = text[text.index("KNOWN LIMITS"):]
        for cls in ("Hypercar", "LMP2", "LMP3", "GTE"):
            self.assertIn(cls, limits)

    def test_the_read_me_and_changelog_name_this_version(self):
        init = (ROOT / "race_engineer" / "__init__.py").read_text(encoding="utf-8")
        version = re.search(r'__version__ = "(.+)"', init).group(1)
        text = (PACKAGING / "READ ME.txt").read_text(encoding="utf-8")
        self.assertIn(f"NEW IN THIS VERSION ({version})", text)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog, rf"\n## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\n")
        self.assertIn(f"[{version}]: https://github.com/yiddifliddo/race-pitwall/compare/", changelog)
        self.assertIn(f"compare/v{version}...HEAD", changelog)

    def test_the_build_packs_every_module_and_the_web_pages(self):
        build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        self.assertIn("--collect-submodules race_engineer", build)
        # From the copy in build\src that carries -Version (the source tree is never changed).
        self.assertIn(r'--add-data "$src\race_engineer\web;race_engineer\web"', build)
        self.assertIn('Copy-Item (Join-Path $root "race_engineer") (Join-Path $src "race_engineer") -Recurse', build)
        self.assertLess(build.index("Push-Location $src"), build.index("-m PyInstaller run.py"))
        # The whole web folder goes in, so the touch tabs' files and the Stops page ship with the pages.
        web = ROOT / "race_engineer" / "web"
        # (and the chequered flag the Main and Pit screens play at the player's finish, and its still)
        for name in ("index.html", "pit.html", "review.html", "stops.html", "tabs.css", "tabs.js",
                     "chequered-flag.mp4", "chequered-flag.jpg"):
            self.assertTrue((web / name).is_file(), name)
        self.assertNotIn("Exclude", build[build.index('Copy-Item (Join-Path $root "race_engineer")'):][:200])
        # Program files, not data: an update brings them like the other pages.
        import sys
        sys.path.insert(0, str(ROOT))
        from race_engineer import updater
        for name in ("stops.html", "tabs.css", "tabs.js", "chequered-flag.mp4", "chequered-flag.jpg"):
            rel = f"_internal/race_engineer/web/{name}"
            self.assertEqual(updater.safe_rel(rel), rel)
            self.assertFalse(updater.protected(rel), name)

    def test_the_stream_deck_icons_go_in_the_zip(self):
        build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        self.assertIn('Copy-Item (Join-Path $root "streamdeck\\png") (Join-Path $app "streamdeck\\png") -Recurse', build)
        # Copied before files.txt is written (release.py publish), so the icons are on it and updates bring them.
        self.assertLess(build.index('(Join-Path $app "streamdeck\\png")'), build.index('"release.py"), "publish"'))
        icons = sorted(p.name for p in (ROOT / "streamdeck" / "png").glob("*.png"))
        for name in ("start.png", "bernie.png", "plan_a.png", "limits.png"):
            self.assertIn(name, icons)
        # Program files, not data: the updater may install them.
        import sys
        sys.path.insert(0, str(ROOT))
        from race_engineer import updater
        for name in icons:
            self.assertFalse(updater.protected(f"streamdeck/png/{name}"), name)
            self.assertEqual(updater.safe_rel(f"streamdeck/png/{name}"), f"streamdeck/png/{name}")
        # The tester is told where they are.
        text = " ".join((PACKAGING / "READ ME.txt").read_text(encoding="utf-8").split())
        self.assertIn("streamdeck\\png", text)
        self.assertIn("start.png", text)


class ClaudeLinkPackagingTests(unittest.TestCase):
    """The Claude link goes into RaceEngineer.exe: Anthropic's package and what it imports, each
    pinned and credited at that exact version."""

    @classmethod
    def setUpClass(cls):
        cls.build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        cls.main = pyinstaller_call(cls.build, "run.py")
        cls.pins = load_claude_packages().PACKAGES
        cls.notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")

    def test_anthropic_is_bundled(self):
        self.assertIsNone(re.search(r"--exclude-module anthropic(\s|`|$)", self.main))
        self.assertIn("--collect-submodules anthropic", self.main)
        # Its aiohttp transport needs aiohttp, which is not installed: left out, so not credited.
        self.assertIn("--exclude-module anthropic._vendor", self.main)
        self.assertIn("--exclude-module aiohttp", self.main)
        # pydantic's mypy plugins would pull in setuptools; neither is needed to run.
        for module in ("pydantic.mypy", "pydantic.v1.mypy", "setuptools"):
            self.assertIn(f"--exclude-module {module}", self.main)

    def test_every_pinned_package_goes_in_with_its_metadata(self):
        for name in self.pins:
            self.assertIn(f"--copy-metadata {name} ", self.main + " ", name)
        self.assertEqual(len(re.findall(r"--copy-metadata ", self.main)), len(self.pins))
        self.assertIn("anthropic", self.pins)
        self.assertEqual(self.pins["anthropic"][0], "2.20.0")

    def test_the_build_checks_the_pins_before_and_the_packing_after(self):
        check = self.build.index('claude_packages.py") check')
        packed = self.build.index('claude_packages.py") packed')
        self.assertLess(check, self.build.index("-m PyInstaller run.py"))
        self.assertGreater(packed, self.build.index("-m PyInstaller run.py"))
        self.assertLess(packed, self.build.index("voice_helper.py --name"))
        # Both stop the build.
        for at in (check, packed):
            self.assertIn("throw", self.build[at:at + 400])

    def test_the_pin_check_needs_a_package_new_enough_for_the_request(self):
        source = (PACKAGING / "claude_packages.py").read_text(encoding="utf-8")
        self.assertIn("claude_key.package_too_old(anthropic, request_params(", source)

    def test_the_pin_check_finds_a_missing_or_different_package(self):
        cp = load_claude_packages()
        versions = {name: v for name, (v, _m) in cp.PACKAGES.items()}
        versions["anthropic"] = "1.0.0"
        del versions["truststore"]

        def version(name):
            if name not in versions:
                raise importlib.metadata.PackageNotFoundError(name)
            return versions[name]
        from unittest import mock
        with mock.patch("importlib.metadata.version", side_effect=version):
            problems = cp.check()
        self.assertEqual(problems, ["anthropic is 1.0.0, the notices credit 2.20.0",
                                    "truststore is not installed (needed: 0.10.5)"])

    def test_the_packed_check_reads_pyinstallers_analysis(self):
        cp = load_claude_packages()
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            toc = Path(tmp) / "Analysis-00.toc"
            toc.write_text(" ".join(f"('{m}', 'x', 'PYMODULE')" for _v, m in cp.PACKAGES.values()), encoding="utf-8")
            self.assertEqual(cp.packed(toc), [])
            toc.write_text("('anthropic._client', 'x', 'PYMODULE')", encoding="utf-8")
            self.assertIn("pydantic", cp.packed(toc))
            self.assertNotIn("anthropic", cp.packed(toc))

    def test_every_package_is_credited_at_its_version(self):
        section = self.notices[self.notices.index("THE CLAUDE LINK:"):self.notices.index("PYTHON AND PYINSTALLER\n---")]
        for name, (version, _m) in self.pins.items():
            self.assertRegex(" ".join(section.split()), rf"{re.escape(name)} {re.escape(version)}\b", name)
            licence = PACKAGING / "licences" / f"{name}-{version}-licence.txt"
            self.assertTrue(licence.exists(), licence.name)
            text = licence.read_text(encoding="utf-8")
            self.assertRegex(text.splitlines()[0].lower().replace("_", "-"), rf"^{re.escape(name)} {re.escape(version)}$")
            self.assertIn("copied word for word", text)
        for sbom in ("pydantic-core-2.50.5-sbom.cyclonedx.json", "jiter-0.19.0-sbom.cyclonedx.json"):
            self.assertTrue((PACKAGING / "licences" / sbom).exists(), sbom)
            self.assertIn(sbom, " ".join(self.notices.split()))
        self.assertIn("Copyright 2023 Anthropic, PBC.", section)
        self.assertIn("THE CLAUDE LINK", self.notices[:self.notices.index("The engineer's voice is a separate program")])
        # No licence file is left over from a package that is no longer pinned.
        names = {f"{n}-{v}-licence.txt" for n, (v, _m) in self.pins.items()}
        for f in (PACKAGING / "licences").glob("*-licence.txt"):
            self.assertIn(f.name, names)

    def test_the_licence_texts_are_the_packages_own(self):
        # Word for word from the installed package's dist-info (checked where the build Python has them).
        for name, (version, _m) in self.pins.items():
            try:
                dist = importlib.metadata.distribution(name)
            except importlib.metadata.PackageNotFoundError:
                continue
            if dist.version != version:
                continue
            ours = (PACKAGING / "licences" / f"{name}-{version}-licence.txt").read_text(encoding="utf-8")
            files = [f for f in dist.files or [] if re.search(r"dist-info[/\\](licenses[/\\])?LICEN[CS]E[^/\\]*$", str(f))]
            self.assertTrue(files, name)
            for f in files:
                self.assertIn(Path(f.locate()).read_text(encoding="utf-8").rstrip("\n"), ours, f"{name}: {f}")


class VoicePackagingTests(unittest.TestCase):
    """The Piper voice goes in as a separate program, RaceEngineerVoice.exe, with its credits."""

    def setUp(self):
        self.build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")

    def pyinstaller_call(self, script):
        return pyinstaller_call(self.build, script)

    def test_the_main_exe_has_no_voice_parts(self):
        main = self.pyinstaller_call("run.py")
        for module in ("sherpa_onnx", "onnx", "numpy"):
            self.assertIn(f"--exclude-module {module}", main)
        self.assertIn("--name RaceEngineer ", main)

    def test_the_voice_exe_has_no_claude_link(self):
        helper = self.pyinstaller_call(r"race_engineer\voice_helper.py")
        self.assertRegex(helper, r"--exclude-module anthropic(\s|`)")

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
        for words in ("THE VOICE", "voice\\ folder", "about 100 MB", "THIRD-PARTY-NOTICES.txt", "licences folder",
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
                     PACKAGING / "claude_packages.py", PACKAGING / "Set up Claude link.bat", PACKAGING / "release.py",
                     ROOT / "tools" / "fake_release.py", ROOT / "tools" / "check_release.py",
                     ROOT / "tools" / "fake_game_map.py", ROOT / "race_engineer" / "updater.py",
                     PACKAGING / "Demo race (no game needed).bat", ROOT / "race_engineer" / "claude_setup.py",
                     *sorted((PACKAGING / "licences").iterdir())]:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:\\Users\\", path.name)
            self.assertNotRegex(text, r"192\.168\.2\.", path.name)


class StartWindowPackagingTests(unittest.TestCase):
    """RaceEngineer.exe opens the same grey start window as running from source: tkinter and Tcl/Tk go
    in (never into the voice program), the built program's self-test makes a Tk window and closes it
    before anything is zipped, Tcl/Tk is credited, and the files next to the exe still start the
    console race engineer with their options."""

    @classmethod
    def setUpClass(cls):
        cls.build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        cls.main = pyinstaller_call(cls.build, "run.py")
        cls.helper = pyinstaller_call(cls.build, r"race_engineer\voice_helper.py")

    def test_tkinter_goes_into_the_race_engineer_only(self):
        self.assertIsNone(re.search(r"--exclude-module tkinter(\s|`|$)", self.main))
        self.assertRegex(self.helper, r"--exclude-module tkinter(\s|`)")
        # Every tkinter part the start window, its Race Day Brief (and run.py's "could not open" box)
        # imports goes in.
        used = set()
        for name in ("race_engineer/launcher.py", "race_engineer/briefwindow.py", "run.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            used |= set(re.findall(r"from tkinter import (\w+)", text))
        self.assertTrue(used)
        self.assertIn("--hidden-import tkinter ", self.main)
        for part in used:
            self.assertIn(f"--hidden-import tkinter.{part}", self.main)

    def test_the_built_program_passes_its_self_test_before_it_is_zipped(self):
        check = self.build.index('& (Join-Path $app "RaceEngineer.exe") --self-test')
        self.assertLess(self.build.index("Move-Item (Join-Path $voiceDist"), check)   # the voice is in by then
        self.assertLess(check, self.build.index("release.py\"), \"publish\""))
        self.assertIn("failed its self-test", self.build[check:check + 400])

    def test_tcl_tk_is_credited_word_for_word(self):
        notices = (PACKAGING / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        name = "tcl-tk-8.6.15-license-terms.txt"
        licence = PACKAGING / "licences" / name
        self.assertIn(name, notices)
        self.assertIn("Tcl/Tk 8.6.15", notices)
        text = licence.read_text(encoding="utf-8")
        self.assertIn("copied word for word", text)
        try:
            import tkinter
            patch = tkinter.Tcl().eval("info patchlevel")
        except Exception:                            # noqa: BLE001 - no Tcl here: the text is still there
            patch = None
        if patch is not None:
            self.assertEqual(patch, "8.6.15", "the build Python's Tcl/Tk changed: credit the new version")
        import sys
        terms = Path(sys.base_prefix) / "tcl" / "tk8.6" / "license.terms"
        if terms.is_file():
            self.assertIn(" ".join(terms.read_text(encoding="utf-8").split()), " ".join(text.split()))

    def test_the_files_next_to_the_exe_still_start_the_console(self):
        demo = (PACKAGING / "Demo race (no game needed).bat").read_text(encoding="utf-8")
        self.assertRegex(demo, r'"%~dp0RaceEngineer\.exe" --source sim')
        claude = (PACKAGING / "Set up Claude link.bat").read_text(encoding="utf-8")
        self.assertIn('"%~dp0RaceEngineer.exe" --setup-claude', claude)

    def test_the_read_me_tells_the_tester_about_the_start_window(self):
        text = " ".join((PACKAGING / "READ ME.txt").read_text(encoding="utf-8").split())
        for words in ("start window", "RaceEngineer.exe --server", "Start the race engineer when this window opens"):
            self.assertIn(words, text)


class ReleaseFilesTests(unittest.TestCase):
    """What build.ps1 makes for updates, and the words that go with a version."""

    @classmethod
    def setUpClass(cls):
        cls.build = (PACKAGING / "build.ps1").read_text(encoding="utf-8")
        cls.changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        cls.readme = (PACKAGING / "READ ME.txt").read_text(encoding="utf-8")
        init = (ROOT / "race_engineer" / "__init__.py").read_text(encoding="utf-8")
        cls.version = re.search(r'__version__ = "(.+)"', init).group(1)

    def test_the_build_makes_every_release_file(self):
        for words in ("[string]$Version", "[string]$UpdateTestRoot", "[switch]$SkipTests", "[switch]$NoVoice",
                      "release.py", "voice-id", "publish", "--update-test-root", "--blocked", "--manual-only"):
            self.assertIn(words, self.build)
        # -Version is checked the updater's way, and stamped into the copy that is packed.
        self.assertIn(r"'^\d{1,4}\.\d{1,4}\.\d{1,4}(-(test|rc)\d{1,4})?$'", self.build)
        self.assertIn("__version__", self.build)
        # Old release files go before new ones are made, and the zip is no longer Compress-Archive's.
        self.assertIn("latest.json", self.build)
        self.assertIn("SHA256SUMS.txt", self.build)
        self.assertNotIn("Compress-Archive", self.build)
        # The voice id is made from the voice build's inputs, after the voice program answers --version.
        voice_id = self.build.index('"release.py") voice-id')
        self.assertLess(self.build.index('"RaceEngineerVoice.exe") --version'), voice_id)
        self.assertIn("voice-id.txt", self.build)

    def test_the_version_is_the_same_everywhere(self):
        self.assertRegex(self.version, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        self.assertIn(f"## [{self.version}] - ", self.changelog)
        self.assertIn(f"NEW IN THIS VERSION ({self.version})", self.readme)
        # [Unreleased] straight above it: empty after a release, then only the changes made since
        # (### headings and their lines), never another version.
        head = self.changelog[self.changelog.index("## [Unreleased]"):self.changelog.index(f"## [{self.version}]")]
        self.assertEqual(head.split()[:2], ["##", "[Unreleased]"])
        self.assertNotRegex(head[len("## [Unreleased]"):], r"(?m)^## ")
        for line in head.splitlines()[1:]:
            self.assertRegex(line, r"^(|### (Added|Changed|Fixed|Removed|Deprecated|Security)|- .*|  .*)$")
        self.assertIn(f"[Unreleased]: https://github.com/yiddifliddo/race-pitwall/compare/v{self.version}...HEAD",
                      self.changelog)

    def test_the_driver_notes_are_plain_and_three_to_six(self):
        spec = importlib.util.spec_from_file_location("release_notes", PACKAGING / "release.py")
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        notes = release.driver_notes(self.changelog, self.version)
        self.assertTrue(3 <= len(notes) <= 6, notes)
        release.check_notes(notes, self.version)
        for note in notes:
            self.assertNotRegex(note, r"\.(py|json|txt|ps1|md)\b", note)
            self.assertNotIn("`", note)
            self.assertNotIn("km/h", note)

    def test_the_read_me_tells_the_tester_about_updates(self):
        for heading in ("UPDATES", "UPDATING FROM 0.6.x BY HAND", "ANTIVIRUS"):
            self.assertRegex(self.readme, rf"\n{re.escape(heading)}")
        text = " ".join(self.readme.split())
        for words in ("Updates are on: new versions download while the game is closed and go in next time you "
                      "start the race engineer.", "Keep that", "Just tell me", "Never check", "--no-update-check",
                      "settings.json", "Program Files", "OneDrive", "Windows Security"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
