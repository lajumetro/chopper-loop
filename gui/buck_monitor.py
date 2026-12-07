"""Buck Monitor 2: GUI desktop closed-loop buck converter.

    python buck_monitor.py            buka dengan jalur terakhir (default: simulasi)
    python buck_monitor.py --sim      langsung jalankan simulator (tanpa board)
    python buck_monitor.py --usb      mulai di mode USB
    python buck_monitor.py --wifi     mulai di mode WiFi (ESP32-C3 bridge)

Butuh Python 3.9+, Tkinter, pyserial (untuk USB). matplotlib opsional (ekspor PNG).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from buckgui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
