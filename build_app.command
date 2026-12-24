#!/bin/zsh
set -eu
cd -- "${0:A:h}"
mkdir -p .build
icon="vnpy/vnpy/trader/ui/ico/vnpy.ico"
.venv/bin/python -m PyInstaller --noconfirm --windowed --onedir --name 未元行情 --osx-bundle-identifier local.weiyuan.market --icon "$PWD/$icon" --add-data "$PWD/$icon:vnpy/vnpy/trader/ui/ico" --specpath .build --workpath .build/work --distpath .build/out --paths "$PWD/vnpy" --exclude-module matplotlib --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineQuick --exclude-module pytest --exclude-module tkinter "$PWD/launch.py"
