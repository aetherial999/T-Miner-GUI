"""Точка входа для запуска из исходников и для PyInstaller."""

from __future__ import annotations

import multiprocessing
import sys


def main() -> int:
    from gui.app import main as gui_main

    return gui_main()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
