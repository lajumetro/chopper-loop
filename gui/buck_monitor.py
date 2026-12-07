"""Buck Monitor 2: closed-loop buck converter desktop GUI.

    python buck_monitor.py            open with last used transport (default: simulation)
    python buck_monitor.py --sim      launch simulator directly (no board required)
    python buck_monitor.py --usb      start in USB mode
    python buck_monitor.py --wifi     start in WiFi mode (ESP32-C3 bridge)

Requires Python 3.9+, Tkinter, pyserial (for USB). matplotlib optional (PNG export).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from buckgui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
