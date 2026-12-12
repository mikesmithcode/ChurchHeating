
## .env file details

- Login to router web admin panel and find a device WiserHeatxxxxxx and copy down its IP address
- Add a DHCP reservation for the device in your router settings to ensure it always gets the same IP address.
- Press setup on WiserHub, connect to hub wifi and open http://192.168.8.1/secret
- or Connect to the hub wifi and in PowerShell run the following command to get the secret key: 

```powershell
Invoke-RestMethod -Method Get -UseBasicParsing -Uri http://192.168.8.1/secret/
```

