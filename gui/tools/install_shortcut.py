"""Buat shortcut "Buck Monitor" (klik 2x, tanpa jendela console, dengan logo).

    python gui/tools/install_shortcut.py              Desktop + folder Program + Start Menu
    python gui/tools/install_shortcut.py --no-desktop tanpa Desktop

Hanya Windows. Shortcut menjalankan pythonw.exe dari Python yang dipakai untuk
menjalankan skrip ini, jadi jalankan ulang bila Python dipindah/diganti.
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
        sys.exit("Hanya untuk Windows. Di OS lain jalankan: python gui/buck_monitor.py")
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
