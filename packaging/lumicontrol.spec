# -*- mode: python ; coding: utf-8 -*-
# Gera dist/LumiControl/ com dois executáveis que compartilham as mesmas bibliotecas:
#   LumiControl.exe      — sem janela: duplo clique abre o aplicativo de bandeja
#   lumicontrol-cli.exe  — com console: comandos (status, set-password, lan on, ...)
# Uso: pyinstaller packaging/lumicontrol.spec --noconfirm

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
ICON = str(ROOT / "lumicontrol" / "web" / "favicon.ico")

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("lumicontrol")
    + ["websockets.legacy", "websockets.asyncio.server", "tzdata", "pystray._win32", "PIL._tkinter_finder"]
)

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "lumicontrol" / "web"), "lumicontrol/web"), (str(ROOT / "config.example.toml"), ".")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)

gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LumiControl", console=False, icon=ICON,
          upx=False, disable_windowed_traceback=False)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="lumicontrol-cli", console=True, icon=ICON, upx=False)

coll = COLLECT(gui, cli, a.binaries, a.datas, name="LumiControl", upx=False)
