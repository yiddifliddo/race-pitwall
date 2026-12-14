"""Double-click to open the race engineer's start window: choose the settings, then press Start.
(Opens with pythonw, so no black console window. "Start race engineer.bat" does the same.)"""
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
from race_engineer.launcher import main  # noqa: E402

main()
