# PyInstaller 6.17.0; one shared independent Python/Tk runtime, GUI and console entry points.
from pathlib import Path
root = Path(SPECPATH)
a = Analysis([str(root / 'run.py')], pathex=[str(root / 'src')],
             binaries=[], datas=[(str(root / 'src' / 'board_shell' / 'js'), 'board_shell/js')],
             hiddenimports=['board_shell.ui', 'board_shell.ui_acceptance', 'board_shell.display', 'board_shell.window_icons', 'board_shell.core', 'board_shell.eda', 'board_shell.report', 'board_shell.assembly', 'board_shell.stl'],
             hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=['PIL', 'pip', 'setuptools', 'pytest'],
             noarchive=False)
pyz = PYZ(a.pure)
gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name='板壳校核',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, icon=str(root / 'assets' / 'workbench.ico'), manifest=str(root / 'assets' / 'BoardShell.manifest'))
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name='BoardShellCLI',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=True, icon=str(root / 'assets' / 'workbench.ico'), manifest=str(root / 'assets' / 'BoardShell.manifest'))
coll = COLLECT(gui, cli, a.binaries, a.datas, strip=False, upx=False, name='BoardShellCheck')

