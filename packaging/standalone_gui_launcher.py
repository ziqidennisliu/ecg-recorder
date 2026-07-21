"""Package-aware launcher for the two standalone Tkinter GUIs."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

from tk_runtime import prepare_tcl_tk


GUI_TARGETS = {
    "ad5933": ("GUI_script.ad5933.ad5933_gui", "AD5933GUI"),
    "oximeter_gui": ("GUI_script.oximeter.oximeter_gui", "OximeterGUI"),
    "polar_gui": ("GUI_script.polar.polar_gui", "PolarH10GUI"),
}


def main() -> None:
    prepare_tcl_tk()
    executable_name = Path(sys.executable).stem.lower()
    try:
        module_name, class_name = GUI_TARGETS[executable_name]
    except KeyError as exc:
        raise RuntimeError(f"Unknown standalone GUI executable: {executable_name}") from exc

    module = importlib.import_module(module_name)
    application_class = getattr(module, class_name)
    application_class().mainloop()


if __name__ == "__main__":
    main()
