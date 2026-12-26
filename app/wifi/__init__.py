"""BKS Members Wi-Fi: a separate module. See docs/WIFI.md.

rules.py     who may use the Wi-Fi, and what is left of the day. Reads the membership, never changes it.
service.py   connect, disconnect, block, count. Knows no brand of hardware.
hardware.py  the only place that knows a brand (UniFi). A new brand is a new class here.
api.py       the pages of the office, the BKS Elite app and the sign-in page (captive portal).
"""
