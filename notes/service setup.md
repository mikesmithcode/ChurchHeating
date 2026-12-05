# configure pi to run automatically on boot

sudo nano /etc/systemd/system/church-heating.service

paste in the following:
[Unit]
Description=Church Heating Automation
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=slheating
WorkingDirectory=/home/slheating/ChurchHeating
ExecStart=/home/slheating/ChurchHeating/.venv/bin/python /home/slheating/ChurchHeating/main.py
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target


Then 

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now church-heating.service
sudo systemctl status church-heating.service
sudo journalctl -u church-heating.service -f
```
