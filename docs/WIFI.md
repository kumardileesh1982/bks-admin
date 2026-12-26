# BKS Members Wi-Fi: design

A separate module in `app/wifi/`. It reads the membership and never changes it. It is off until the office chooses the hardware and switches it on.

**About Flutter:** the repository has no Flutter app. BKS Elite is a web app at `/app`, which can be put on the phone's home screen. The Wi-Fi Access page is built there. A Flutter app can use the same endpoints later.

## 1. Database changes
Migration `0023_member_wifi.py` adds six tables. No old table changes and no member record is copied. A person is a key: `M12` is member 12, `F3` is family member 3.

| Table | What it holds |
|---|---|
| `wifi_blocks` | Who is blocked, why, by whom |
| `wifi_devices` | Devices of a person: address (MAC), name, last use |
| `wifi_sessions` | Each connection: start, end, time, data, access point |
| `wifi_usage` | Time and data of each person for each day |
| `wifi_events` | Login history, also the refused ones |
| `wifi_codes` | Fingerprint of the temporary code, never the code itself |

The rules are in the settings table (`wifi_...`). Changes by the office are in the activity log.

## 2. Endpoints
| Who | Endpoint |
|---|---|
| Office, `wifi.view` | `GET /wifi/overview`, `/wifi/people`, `/wifi/people/{key}`, `/wifi/history`, `/wifi/report`, `/wifi/report.xlsx` |
| Office, `wifi.manage` | `GET/PUT /wifi/settings`, `POST /wifi/test`, `/wifi/sessions/{id}/stop`, `/wifi/people/{key}/block`, `/unblock`, `/wifi/devices/{id}/remove` |
| Member, signed in | `GET /member-app/wifi`, `POST /member-app/wifi/code`, `/member-app/wifi/devices/{id}/disconnect`, `/remove` |
| Sign-in page | `GET /guest/s/{site}/` (UniFi sends devices here), `GET /wifi/portal`, `POST /wifi/portal/connect` |

`POST /wifi/portal/connect` is the external authentication API: `{mac, code, device, place}` or, instead of the code, the sign-in token of BKS Elite.

## 3. Office pages
Menu **Entry > Member Wi-Fi**: Connected now, Members (search, use, devices, block), Login history, Reports (with Excel), Rules and hardware.
The admin has everything. The Office Secretary can look. Other people get the two permissions in Staff logins.

## 4. App pages
BKS Elite **More > Wi-Fi Access**: allowed or why not, code and QR, time and data left, devices (disconnect, remove), instructions, history. Each person sees only the own. The menu item shows only when the Wi-Fi is started.

## 5. Sign-in and security
1. The device joins BKS Members Wi-Fi. UniFi opens `/guest/s/default/?id=<device>&ap=<access point>`.
2. The member writes the code from BKS Elite, or signs in with the email.
3. The server checks: Wi-Fi on, membership active, paid (with the grace days), family allowed, not blocked, time and data left, number of devices.
4. If all is right, the hardware is told to allow this device for the time, data and speed that are left.
5. Every minute the server counts the use and stops a device when the membership ends, the day's limit is used, or the office blocks.

- The code is random, works once and for 5 minutes. The QR holds only the address of the sign-in page and the code: no name, number, CPR or password.
- Codes are for typing. A phone cannot scan its own screen, and the small sign-in window of most phones has no camera.
- 8 wrong codes from one device: wait 10 minutes.
- The UniFi key is only in Render, never in the database or on a page.
- BKS keeps the time, amount of data and device. Not the websites. Login history goes away after 90 days (a setting); the daily totals stay.
- The hardware knows a device only by its address (MAC). Somebody with technical skill can copy an address. This is true for every sign-in page Wi-Fi. "A known device connects without a code" is therefore off by default.

## 6. Hardware plan
`hardware.py` is the only file that knows a brand. It has three actions: `allow`, `stop`, `look`. A new brand is a new class there.

**What to buy:** a UniFi console or gateway that runs UniFi Network, with firmware 5.0.3 or newer (needed for the cloud connector), and access points for the halls. A supplier should measure the building first.

**Set up, when it is installed:**
1. In UniFi make a guest network (own VLAN, separate from the office network) and the Wi-Fi name BKS Members Wi-Fi with the hotspot portal on.
2. Hotspot > Landing page > External Portal Server: the address of this website.
3. Allow this website before sign-in (Authorization Access), so that the sign-in page and BKS Elite open.
4. Make an API key in UniFi. In Render > Environment add `UNIFI_URL` = `https://api.ui.com/v1/connector/consoles/<console id>` and `UNIFI_API_KEY`. With more than one site also `UNIFI_SITE_ID`.
5. Member Wi-Fi > Rules and hardware: choose Ubiquiti UniFi, Save, Test the connection, then switch on.

Limits: the cloud connector takes 100 requests a minute. The server asks about 30 devices a minute, so with more devices each one is checked less often: 300 devices about every 10 minutes. The time still counts. UniFi itself also keeps the time, data and speed limit, also when this website does not answer.

## 7. Upload and testing
1. Upload the update. Nothing changes for members.
2. Choose **Practice** and switch it on for a short test, then off again. Members would see the page with the note "Test only".
3. With the real hardware: one access point and three phones (iPhone, Android, laptop) before the whole building.
4. Check: a paid member, a member with dues, a blocked member, a third device, the end of the data, and Disconnect.
5. Compare the data in Member Wi-Fi with UniFi for one day. If the console does not report the data of a device, the time is still counted and UniFi still keeps the data limit of each connection, but the reports show 0 MB.

Tested here: `tests/test_wifi.py`, with a pretended UniFi console. Not tested: a real UniFi console.
