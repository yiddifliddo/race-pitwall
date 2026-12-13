"""Runs the build PC's PyInstaller with the voice's own Python (.venv-voice), for build.ps1.

    .venv-voice\\Scripts\\python.exe -I packaging\\pyi_run.py <folder holding PyInstaller> <PyInstaller arguments...>

PyInstaller is not installed into .venv-voice (only sherpa-onnx and onnx are). Its folder (the build
PC's user site-packages) is added at the END of the search path, after .venv-voice's own packages, so
nothing else in that folder (another sherpa-onnx, numpy...) can be packed in place of the venv's
pinned sherpa-onnx 1.13.8. PYTHONPATH would put it first. PyInstaller's helper processes are given
this same search path by PyInstaller itself.
"""
import sys

if len(sys.argv) < 3:
    raise SystemExit(__doc__)
sys.path.append(sys.argv[1])

import PyInstaller.__main__  # noqa: E402

PyInstaller.__main__.run(sys.argv[2:])
