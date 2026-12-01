"""Launcher for MCP clients: python run_server.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from presfc_pack.mcp_server import main  # noqa: E402

main()
