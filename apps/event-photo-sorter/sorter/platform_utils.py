"""
The few things that differ between Windows, macOS and Linux: opening a
folder in the file manager, and showing a native "pick a folder" dialog on
the host machine.
"""
import os
import subprocess
import sys


def open_in_file_manager(path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa: only exists on Windows
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def pick_folder_dialog(title="Pick the folder of photos to sort"):
    """Returns the chosen path, "" if the user cancelled. Raises on failure.

    macOS uses AppleScript instead of tkinter: AppKit only allows windows on
    the main thread, and Flask handles requests on worker threads, so a Tk
    dialog there crashes the whole server. osascript runs as its own process,
    so the thread doesn't matter (and it doesn't need Tk installed, which
    Homebrew's Python doesn't ship by default).
    """
    if sys.platform == "darwin":
        safe_title = title.replace('"', "'")
        script = (
            'tell application "System Events" to activate\n'
            f'POSIX path of (choose folder with prompt "{safe_title}")'
        )
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode != 0:
            if "-128" in r.stderr:  # "User canceled."
                return ""
            raise RuntimeError(r.stderr.strip() or "osascript failed")
        return r.stdout.strip().rstrip("/") or "/"

    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askdirectory(title=title) or ""
    finally:
        root.destroy()
