"""Compatibility entry: the workbench is hosted by the unified platform Worker."""
from __future__ import annotations
import argparse
from pathlib import Path
import subprocess
import sys

CANONICAL = Path(r'G:\mingshu\01-研发与技术负责人\项目\PRJ-202611-001\platform')

def run(action, open_browser=False):
    controller = CANONICAL / 'tools/unified_stack.py'
    if not controller.is_file():
        raise RuntimeError('统一启动入口不存在，请恢复项目源码后使用 Start-Platform.cmd。')
    command = [sys.executable, '-B', str(controller), action]
    if action == 'start' and open_browser:
        command.append('--open')
    result = subprocess.run(command)
    if result.returncode:
        raise SystemExit(result.returncode)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'status', 'stop'])
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    run(args.action, args.open)
