import time
import ssl
import httplib2
from google_auth_httplib2 import AuthorizedHttp
from google.oauth2 import service_account
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


class HeatCallTracker:
    """Estimate heat-call time from the status observed between successive samples."""

    def __init__(self) -> None:
        self._last_sample_at: float | None = None
        self._last_state = False
        self._active_seconds = 0.0
        self._observed_seconds = 0.0

    def record_sample(
        self, calling_for_heat: bool, sampled_at: float | None = None
    ) -> None:
        now = time.monotonic() if sampled_at is None else sampled_at
        if self._last_sample_at is not None:
            elapsed = max(now - self._last_sample_at, 0.0)
            self._observed_seconds += elapsed
            if self._last_state:
                self._active_seconds += elapsed

        self._last_sample_at = now
        self._last_state = calling_for_heat

    def snapshot(self) -> tuple[float, float]:
        """Return (active_seconds, observed_seconds) accumulated since the last log."""
        return self._active_seconds, self._observed_seconds

    @staticmethod
    def fraction(snapshot: tuple[float, float]) -> float | None:
        active_seconds, observed_seconds = snapshot
        if observed_seconds <= 0:
            return None
        return active_seconds / observed_seconds

    def discard(self, snapshot: tuple[float, float]) -> None:
        """Remove a successfully logged snapshot without dropping newer samples."""
        active_seconds, observed_seconds = snapshot
        self._active_seconds = max(self._active_seconds - active_seconds, 0.0)
        self._observed_seconds = max(self._observed_seconds - observed_seconds, 0.0)


def _client(credentials_path: str):
    creds = service_account.Credentials.from_service_account_file(
        credentials_path, scopes=SCOPES
    )
    http = httplib2.Http(
        ca_certs=None,
        disable_ssl_certificate_validation=False,
        tls_maximum_version=ssl.TLSVersion.TLSv1_2,
    )
    authed_http = AuthorizedHttp(creds, http=http)
    return build(
        "sheets",
        "v4",
        http=authed_http,
        cache_discovery=False,
    )

def append_heating_log(
    credentials_path: str,
    spreadsheet_id: str,
    row: list,
    tab: str = "log_data",
) -> None:
    """Append a single telemetry row to the heating log Google Sheet."""
    svc = _client(credentials_path)
    svc.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range=f"{tab}!A:J",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()
