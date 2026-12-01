"""Launcher: python presfc.py <command> ...   (same as python -m presfc_pack)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from presfc_pack.cli import main  # noqa: E402

sys.exit(main())
