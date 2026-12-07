"""MTS Pi Installer: writes the ready-made card for the Raspberry Pi and fills in its settings.

cards.py     which disks may be written (SD cards and USB sticks, never anything else)
releases.py  the latest card image on GitHub, downloaded and checked
writer.py    the image onto the card, read back and compared
config.py    the settings file on the card (mtspi.txt) and the CarPlay icon
cli.py       all of it from a terminal;  app.py  the window
"""
__version__ = "0.8"
