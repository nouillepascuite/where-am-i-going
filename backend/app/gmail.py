import base64
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import ClassVar

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build

from app.config import settings

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class _TextExtractor(HTMLParser):
    # HTMLParser still calls handle_data() for <script>/<style> contents (it
    # only skips re-parsing them as tags) - without this, inline CSS and JS
    # end up concatenated into the "extracted text", often dwarfing the
    # actual email content in marketing-heavy confirmation emails.
    _SKIP_TAGS: ClassVar[set[str]] = {"script", "style"}

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.chunks.append(data)


def _strip_html(html: str) -> str:
    extractor = _TextExtractor()
    extractor.feed(html)
    return " ".join(chunk.strip() for chunk in extractor.chunks if chunk.strip())


def _decode_body(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def _flatten_parts(payload: dict) -> list[dict]:
    parts = [payload]
    for part in payload.get("parts") or []:
        parts.extend(_flatten_parts(part))
    return parts


def _extract_text(payload: dict) -> str:
    parts = _flatten_parts(payload)
    for part in parts:
        if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
            return _decode_body(part["body"]["data"])
    for part in parts:
        if part.get("mimeType") == "text/html" and part.get("body", {}).get("data"):
            return _strip_html(_decode_body(part["body"]["data"]))
    return ""


def _get_header(payload: dict, name: str) -> str:
    for header in payload.get("headers", []):
        if header["name"].lower() == name.lower():
            return header["value"]
    return ""


def build_gmail_service(refresh_token: str) -> Resource:
    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        scopes=GMAIL_SCOPES,
    )
    return build("gmail", "v1", credentials=credentials, cache_discovery=False)


GMAIL_QUERY_EXCLUSIONS = "-category:promotions -category:social -category:forums"


def list_recent_message_ids(service: Resource, days: int) -> list[str]:
    message_ids: list[str] = []
    page_token = None
    while True:
        response = (
            service.users()
            .messages()
            .list(
                userId="me",
                q=f"newer_than:{days}d {GMAIL_QUERY_EXCLUSIONS}",
                pageToken=page_token,
            )
            .execute()
        )
        message_ids.extend(m["id"] for m in response.get("messages", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return message_ids


def fetch_message(service: Resource, message_id: str) -> tuple[str, str, str, datetime, bool]:
    """Returns (thread_id, subject, body_text, received_at, is_bulk_mail)."""
    msg = service.users().messages().get(userId="me", id=message_id, format="full").execute()
    payload = msg["payload"]
    subject = _get_header(payload, "Subject")
    body_text = _extract_text(payload)
    # internalDate (epoch ms, set by Gmail on receipt) is a reliable anchor
    # for the extraction model - the From/Date header can be missing, spoofed,
    # or in an unparsable format, unlike this server-assigned value.
    received_at = datetime.fromtimestamp(int(msg["internalDate"]) / 1000, tz=UTC)
    # RFC 2369 Precedence: bulk marks mass-distributed mail (newsletters,
    # announcement lists) as opposed to a 1:1 transactional send - unlike
    # List-Unsubscribe, which plenty of genuine booking confirmations also
    # carry (their ESP sets it on everything), this one reliably didn't show
    # up on any real booking confirmation we've seen, only on a newsletter
    # that happened to mention a real dated event in passing.
    is_bulk_mail = "bulk" in _get_header(payload, "Precedence").lower()
    return msg["threadId"], subject, body_text, received_at, is_bulk_mail
