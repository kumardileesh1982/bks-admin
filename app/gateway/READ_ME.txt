BKS GATEWAY - links the BKS website to the Hikvision doors and cameras

You need: one Windows PC at BKS that is always on and is on the same network as the devices.

1. Install Python 3 from https://www.python.org/downloads/ (choose "Install now").
2. Unzip this folder, for example to C:\bks-gateway
3. Open config.ini with Notepad. Under each device write its username and password. Save.
   These passwords stay on this PC. They are never sent to the website.
4. Double-click start_gateway.bat. Leave the window open.
5. On the website open Access. The gateway and each device show "Connected" after about two minutes.

To start it with Windows: press Windows+R, type shell:startup, and put a shortcut to start_gateway.bat there.
Also set the PC to never sleep.

On each Hikvision device:
- Set the correct date, time and time zone (Bahrain, GMT+3).
- Give it a fixed address (for example 192.168.1.64) and write the same address on the website.
- Door reader: use a model that reads QR codes, and switch on QR code reading.
- Camera: connect the barrier to the camera's relay output.

If a device was added later, download the gateway again. The new download has a new key, so replace config.ini
and type the passwords again. Keep the file state.json.

If a device was reset or replaced, close the window, delete state.json and start again. The device then gets the full list.

If something is wrong, look in gateway.log in this folder.
