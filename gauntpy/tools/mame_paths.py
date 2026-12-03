"""Where MAME and its ROM set are, on each machine the owner works on.

``MAME_EXE`` and ``MAME_ROMPATH`` set them. Unset, Windows uses the portable MAME and the
LaunchBox arcade folder, and macOS uses the ``mame`` on PATH (Homebrew's) and
``~/git/MAME_ROMS``. The ROM path is the folder that holds ``gaunt2.zip`` and its parent
``gauntlet.zip``.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys


def default_mame() -> str:
    if "MAME_EXE" in os.environ:
        return os.environ["MAME_EXE"]
    if sys.platform == "win32":
        return r"C:\Portable\MAME\mame.exe"
    return shutil.which("mame") or "mame"


def default_rompath() -> str:
    if "MAME_ROMPATH" in os.environ:
        return os.environ["MAME_ROMPATH"]
    if sys.platform == "win32":
        return r"D:\users\alinsa\LaunchBox\Games\Arcade"
    return str(Path.home() / "git" / "MAME_ROMS")
