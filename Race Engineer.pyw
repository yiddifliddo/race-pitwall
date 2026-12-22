"""Double-click to open the race engineer's start window: choose the settings, then press Start.
(Opens with pythonw, so no black console window. "Start race engineer.bat" does the same.)
If the window cannot open, a small box says why, as RaceEngineer.exe's does in the download."""
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())


def open_window() -> int:
    try:
        from race_engineer.launcher import main
        main()
    except Exception:                             # noqa: BLE001 - shown, never a silent close
        import traceback
        text = traceback.format_exc()
        try:
            from run import window_problem
        except Exception:                         # noqa: BLE001 - the app itself will not load: the bare box
            window_problem = None
        if window_problem is not None:
            window_problem(text)
        else:
            try:
                import tkinter
                from tkinter import messagebox
                root = tkinter.Tk()
                root.withdraw()
                messagebox.showerror("Race engineer", "The start window could not open. python run.py --source "
                                     "auto --lan starts the race engineer without it.\n\n" + text[-1500:], parent=root)
                root.destroy()
            except Exception:                     # noqa: BLE001 - no toolkit at all
                pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(open_window())
