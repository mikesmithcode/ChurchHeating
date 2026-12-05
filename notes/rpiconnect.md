# rpiconnect 

This enables a terminal in the browser to connect to RPi

## setup

On pi:

```bash
sudo apt update
sudo apt full-upgrade -y
sudo apt install rpi-connect-lite
rpi-connect on
rpi-connect signin
```

The signin process asks you to confirm in browser. My rpi account is linked to `mike.smith.code`

## connection

open `connect.raspberrypi.com` in browser and sign in with your Raspberry Pi account. You should see your Pi listed. Click on it to open a terminal in the browser.

