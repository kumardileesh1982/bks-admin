"""Tables of the member Wi-Fi. A person is written as in the rest of the system: M12 is member 12, F3 is family member 3.
No names or membership details are copied here."""
from datetime import date

from sqlalchemy import BigInteger, Boolean, Date, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class WifiBlock(Base):
    __tablename__ = "wifi_blocks"
    who: Mapped[str] = mapped_column(String(20), primary_key=True)
    reason: Mapped[str] = mapped_column(String(300))
    by: Mapped[str] = mapped_column(String(100))
    on: Mapped[date] = mapped_column(Date)


class WifiDevice(Base):
    """A phone or laptop. The address (MAC) is what the Wi-Fi hardware knows."""
    __tablename__ = "wifi_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    who: Mapped[str] = mapped_column(String(20), index=True)
    mac: Mapped[str] = mapped_column(String(17), unique=True)
    name: Mapped[str] = mapped_column(String(60), default="Device")
    first_seen: Mapped[int] = mapped_column(Integer)  # unix seconds, everywhere in this module
    last_seen: Mapped[int] = mapped_column(Integer)


class WifiSession(Base):
    __tablename__ = "wifi_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    who: Mapped[str] = mapped_column(String(20), index=True)
    mac: Mapped[str] = mapped_column(String(17), index=True)
    device: Mapped[str] = mapped_column(String(60))
    place: Mapped[str | None] = mapped_column(String(100))  # the access point
    state: Mapped[str] = mapped_column(String(10), index=True)  # pending, active, ending (must still be told to the hardware), ended, failed
    started: Mapped[int] = mapped_column(Integer, index=True)
    until: Mapped[int] = mapped_column(Integer)
    ended: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(100))
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    checked: Mapped[int] = mapped_column(Integer)  # when the hardware was asked last
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    down: Mapped[int] = mapped_column(BigInteger, default=0)  # bytes
    up: Mapped[int] = mapped_column(BigInteger, default=0)


class WifiUsage(Base):
    """What one person used on one day, all devices together."""
    __tablename__ = "wifi_usage"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    who: Mapped[str] = mapped_column(String(20), primary_key=True)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    down: Mapped[int] = mapped_column(BigInteger, default=0)
    up: Mapped[int] = mapped_column(BigInteger, default=0)


class WifiEvent(Base):
    """Every sign-in, also the refused ones."""
    __tablename__ = "wifi_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[int] = mapped_column(Integer, index=True)
    who: Mapped[str | None] = mapped_column(String(20), index=True)
    mac: Mapped[str | None] = mapped_column(String(17))
    device: Mapped[str | None] = mapped_column(String(60))
    ok: Mapped[bool] = mapped_column(Boolean)
    text: Mapped[str] = mapped_column(String(200))


class WifiCode(Base):
    """The code inside the QR. Only its fingerprint is kept. Works once, for a few minutes."""
    __tablename__ = "wifi_codes"
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    who: Mapped[str] = mapped_column(String(20), index=True)
    expires: Mapped[int] = mapped_column(Integer)


TABLES = (WifiBlock, WifiDevice, WifiSession, WifiUsage, WifiEvent, WifiCode)
