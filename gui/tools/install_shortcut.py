"""Create "Buck Monitor" shortcut (double-click launch, no console window, with icon).

    python gui/tools/install_shortcut.py              Desktop + project folder + Start Menu
    python gui/tools/install_shortcut.py --no-desktop skip Desktop shortcut

Windows only. The shortcut uses pythonw.exe from the Python interpreter used to run
this script, so re-run if Python is moved or replaced.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GUI = os.path.dirname(HERE)
PROGRAM = os.path.dirname(GUI)
ENTRY = os.path.join(GUI, "buck_monitor.py")
ICON = os.path.join(GUI, "assets", "buck.ico")
NAME = "Buck Monitor.lnk"


def pythonw():
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return exe if os.path.exists(exe) else sys.executable


def make(path):
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
          "$s.TargetPath = $env:TGT; $s.Arguments = '\"' + $env:ARG + '\"';"
          "$s.WorkingDirectory = $env:WD; $s.IconLocation = $env:ICO + ',0';"
          "$s.Description = 'Buck Monitor - closed-loop buck converter'; $s.Save()")
    env = dict(os.environ, LNK=path, TGT=pythonw(), ARG=ENTRY, WD=GUI, ICO=ICON)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env, check=True)
    print("shortcut:", path)


def folder(csidl_name):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "[Environment]::GetFolderPath('%s')" % csidl_name],
                         capture_output=True, text=True, check=True).stdout.strip()
    return out or None


def main():
    if os.name != "nt":
        sys.exit("Windows only. On other OSes run: python gui/buck_monitor.py")
    if not os.path.exists(ICON):
        subprocess.run([sys.executable, os.path.join(HERE, "make_icon.py")], check=True)
    targets = [os.path.join(PROGRAM, NAME)]
    if "--no-desktop" not in sys.argv:
        targets.append(os.path.join(folder("Desktop"), NAME))
    start = folder("Programs")
    if start:
        targets.append(os.path.join(start, NAME))
    for t in targets:
        make(t)


if __name__ == "__main__":
    main()
