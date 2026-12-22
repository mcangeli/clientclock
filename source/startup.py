"""Per-user Windows sign-in setting; no administrator rights needed."""
from pathlib import Path
import subprocess
import sys

KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
VALUE = 'ClientClock'


def command():
    if getattr(sys,'frozen',False):
        args=[sys.executable,'--minimized']
    else:
        pythonw=Path(sys.executable).with_name('pythonw.exe')
        args=[str(pythonw),str(Path(__file__).with_name('app.py')),'--minimized']
    return subprocess.list2cmdline(args)


def enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,KEY) as key:
            return winreg.QueryValueEx(key,VALUE)[0] == command()
    except FileNotFoundError:
        return False


def set_enabled(value):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,KEY) as key:
        if value:
            winreg.SetValueEx(key,VALUE,0,winreg.REG_SZ,command())
        else:
            try:
                winreg.DeleteValue(key,VALUE)
            except FileNotFoundError:
                pass
