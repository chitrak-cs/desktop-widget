#!/usr/bin/env python3
"""macOS-style desktop widgets for Ubuntu / GNOME (X11).

    python3 macwidgets.py                 # run the widgets
    python3 macwidgets.py --preview a.png # render them over the wallpaper into a PNG
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from mw.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(HERE))
