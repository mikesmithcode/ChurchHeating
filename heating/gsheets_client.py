import csv
import os
from datetime import date
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build

from heating.config import CONFIG_DIR, GOOGLE_CREDENTIALS_DEFAULT, get_setting, load_config
from heating.date_and_time import parse_date, today_local

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _client(credentials_path: str):
    creds = service_account.Credentials.from_service_account_file(
        credentials_path, scopes=SCOPES
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def _tab_rows(service, spreadsheet_id: str, tab: str) -> list[list[str]]:
    res = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=tab)
        .execute()
    )
    return [[str(c) for c in r] for r in res.get("values", [])]


def _save_csv(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(rows)
    os.replace(tmp, path)


def _read_csv(path: Path) -> list[list[str]]:
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def download_schedule(
    credentials_path: str,
    spreadsheet_id: str,
    out_csv: Path = Path(".cache/schedule.csv"),
    today: date | None = None,
) -> Path:
    """Download 'services' and 'events', keep 'Church' rows on today or future dates."""
    ref_today = today or today_local()
    try:
        svc = _client(credentials_path)
        rows = [["Date", "Start Time", "End Time", "Location", "Type", "Title"]]
        for tab, title_col, kind in [
            ("services", "Services", "service"),
            ("events", "Events", "event"),
        ]:
            raw_rows = _tab_rows(svc, spreadsheet_id, tab)
            if len(raw_rows) < 2:
                continue
            headers = [h.strip() for h in raw_rows[0]]
            for r in raw_rows[1:]:
                padded = r + [""] * (len(headers) - len(r))
                rec = {h: v.strip() for h, v in zip(headers, padded)}

                if rec.get("Location", "").lower() != "church":
                    continue

                row_date = parse_date(rec.get("Date", ""))
                if row_date is None or row_date < ref_today:
                    continue

                rows.append(
                    [
                        rec.get("Date", ""),
                        rec.get("Start Time", ""),
                        rec.get("End Time", ""),
                        rec.get("Location", ""),
                        kind,
                        rec.get(title_col, ""),
                    ]
                )
        _save_csv(out_csv, rows)
    except Exception:
        if not out_csv.exists():
            raise
    return out_csv


def append_heating_log(
    credentials_path: str,
    spreadsheet_id: str,
    row: list,
    tab: str = "Sheet1",
) -> None:
    """Append a single telemetry row to the heating log Google Sheet."""
    svc = _client(credentials_path)
    svc.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=f"{tab}!A:F",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()


def download_preheat(
    credentials_path: str,
    spreadsheet_id: str,
    tab: str = "Sheet1",
    out_csv: Path = Path(".cache/preheat_lookup.csv"),
) -> Path:
    """Download the PreHeat grid and save CSV."""
    try:
        svc = _client(credentials_path)
        rows = _tab_rows(svc, spreadsheet_id, tab)
        if rows:
            _save_csv(out_csv, rows)
    except Exception:
        if not out_csv.exists():
            raise
    return out_csv


def append_heating_log(
    credentials_path: str,
    spreadsheet_id: str,
    row: list,
    tab: str = "Sheet1",
) -> None:
    """Append a single telemetry row to the heating log Google Sheet."""
    svc = _client(credentials_path)
    svc.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=f"{tab}!A:F",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()


if __name__ == "__main__":
    load_config()

    creds_setting = get_setting("GOOGLE_CREDENTIALS_PATH")
    creds_file = str(CONFIG_DIR / creds_setting) if creds_setting else str(GOOGLE_CREDENTIALS_DEFAULT)
    schedule_id = get_setting("SCHEDULE_SHEET_ID")
    preheat_id = get_setting("PREHEAT_SHEET_ID")
    preheat_tab = get_setting("PREHEAT_TAB", "Sheet1")

    sched_file = download_schedule(creds_file, schedule_id)
    preheat_file = download_preheat(creds_file, preheat_id, tab=preheat_tab)

    print(f"Schedule -> {sched_file} ({len(_read_csv(sched_file)) - 1} rows)")
    print(f"Preheat  -> {preheat_file} ({len(_read_csv(preheat_file))} rows)")
