# Raspberry Pi OS & Heating Project Setup Plan

## Goal Description
Set up a headless Raspberry Pi from scratch using an SD card to run the automated church heating control and telemetry stack (`heating`). Based on [pyproject.toml](file:///C:/Code/heating/pyproject.toml) and [README.md](file:///C:/Code/heating/README.md), the Pi needs:
- Network access (for Wiser Heat API, Telegram bot, and Google Sheets API)
- Tailscale for secure external SSH/remote access
- Python >= 3.12 managed via `uv`
- 1-Wire GPIO enabled for the DS18B20 boiler pipe thermometer (`boilertemp.py`)
- A `systemd` service to keep `main.py` running reliably on boot

---

## 1. Which OS to Install
**Recommended:** **Raspberry Pi OS Lite (64-bit)** (Debian Bookworm-based, no desktop environment).
- **Why Lite:** You don't need a GUI; Lite uses less RAM/CPU, boots faster, and has fewer background services.
- **Why 64-bit:** Better performance and prebuilt Python wheels for packages like `pandas` and `numpy` (used in `pyproject.toml`).

---

## 2. Flash the SD Card (on Windows)
1. Download and install **Raspberry Pi Imager** from [raspberrypi.com/software](https://www.raspberrypi.com/software/).
2. Insert your SD card adaptor into your PC.
3. In Raspberry Pi Imager:
   - **Choose Device:** Select your Raspberry Pi model.
   - **Choose OS:** `Raspberry Pi OS (other)` → **Raspberry Pi OS Lite (64-bit)**.
   - **Choose Storage:** Select your SD card.
4. Click **Next** → **Edit Settings** (OS Customisation) **before** writing:
   - **General tab:**
     - Set a hostname (e.g., `heating-pi`).
     - Set a username and password (e.g., `pi` or `mike`).
     - Configure Wi-Fi (SSID, password, and country) if not using Ethernet.
     - Set locale/timezone (e.g., `Europe/London`).
   - **Services tab:**
     - Check **Enable SSH** → **Use password authentication** (or add your SSH public key).
5. Save and write the image to the SD card.

---

## 3. First Boot & System Configuration
1. Insert the SD card into the Raspberry Pi, connect the DS18B20 sensor (if wired), and power it on. Wait ~60–90 seconds for first boot.
2. From Windows PowerShell, connect via SSH:
   ```powershell
   ssh <username>@heating-pi.local
   ```
3. Install Tailscale for secure external access:
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up
   ```
   Follow the login URL printed in the terminal to authorize the Pi on your Tailscale network. You can then SSH from anywhere using `ssh <username>@<tailscale-hostname-or-ip>`.
4. Update the OS and install `git`:
   ```bash
   sudo apt update && sudo apt upgrade -y
   sudo apt install -y git
   ```
4. **Enable 1-Wire for the DS18B20 boiler thermometer** ([boilertemp.py](file:///C:/Code/heating/boilertemp.py)):
   ```bash
   sudo raspi-config
   ```
   Navigate to: **Interface Options** → **1-Wire** → **Yes** → **Finish**, then reboot:
   ```bash
   sudo reboot
   ```

---

## 4. Deploy the Heating Project
1. Install `uv` (Python package/version manager):
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   source ~/.local/bin/env
   ```
2. Clone the repository (or copy it over via `scp`):
   ```bash
   git clone <your-repo-url> ~/heating
   cd ~/heating
   ```
3. Copy your secret/config files from your Windows PC to the Pi (since `.env` and `google.json` are not in git):
   ```powershell
   # Run from Windows PowerShell in C:\Code\heating
   scp .env google.json <username>@heating-pi.local:~/heating/
   ```
4. Install Python and project dependencies:
   ```bash
   uv sync
   ```
5. Test running the app manually:
   ```bash
   uv run python main.py
   ```

---

## 5. Run Automatically on Boot (`systemd`)
Once `main.py` works manually, create a `systemd` service so it starts on boot and restarts if it crashes:
```bash
sudo nano /etc/systemd/system/heating.service
```
Example service unit:
```ini
[Unit]
Description=Church Heating Control & Telemetry
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=<username>
WorkingDirectory=/home/<username>/heating
ExecStart=/home/<username>/.local/bin/uv run python main.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```
Enable and start it:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now heating.service
sudo systemctl status heating.service
```

---

## Verification Plan
- **SSH & OS:** Confirm `ssh <username>@heating-pi.local` connects and `uname -m` shows `aarch64` (for 64-bit).
- **1-Wire Sensor:** Confirm `/sys/bus/w1/devices/28-*` exists after enabling 1-Wire and rebooting.
- **App & Integrations:** Run `uv run python main.py` and verify Telegram `/temp`, Wiser connection, and Google Sheets logging work without errors.
- **Auto-start:** Reboot the Pi (`sudo reboot`) and verify `sudo systemctl status heating.service` shows `active (running)`.
