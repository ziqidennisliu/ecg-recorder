"""Prepare Tcl/Tk data for frozen GUIs on this Windows Tcl runtime."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import sys


def prepare_tcl_tk() -> None:
    """Copy bundled Tcl/Tk data to a user-profile path Tcl can access."""
    if not getattr(sys, "frozen", False):
        return

    bundle = Path(sys._MEIPASS)
    source_tcl = bundle / "_tcl_data"
    source_tk = bundle / "_tk_data"
    if not source_tcl.is_dir() or not source_tk.is_dir():
        raise RuntimeError("The frozen Tcl/Tk resources are missing.")

    fingerprint = hashlib.sha256((source_tcl / "init.tcl").read_bytes()).hexdigest()[:12]
    cache = Path.home() / ".ppg_gui_runtime" / f"tcltk_{fingerprint}"
    cached_tcl = cache / "tcl8.6"
    cached_tk = cache / "tk8.6"

    if not (cached_tcl / "init.tcl").is_file():
        shutil.copytree(source_tcl, cached_tcl, dirs_exist_ok=True)
    if not (cached_tk / "tk.tcl").is_file():
        shutil.copytree(source_tk, cached_tk, dirs_exist_ok=True)

    os.environ["TCL_LIBRARY"] = cached_tcl.as_posix()
    os.environ["TK_LIBRARY"] = cached_tk.as_posix()
