"""
File importers for household finance data (V32). Pure: bytes in, rows out.

Supported sources (all downloaded by the user from the official sites):
  - המסלקה הפנסיונית (swiftness.co.il): the Excel report, or the XML file from
    the password-protected ZIP (the user unzips it with the password the site
    shows). XML tag names follow the clearing house's holdings interface
    ("ממשק אחזקות", root <Mimshak>).
  - הר הביטוח (harb.cma.gov.il): the "ייצוא לאקסל" export.
  - Our own CSV templates (GET /api/finance/template/{kind}), which always work.

Design notes
  - Header names are matched against alias lists, not one fixed layout: the
    official exports change over time and were not available to test against,
    so every import goes through a PREVIEW the user checks before saving.
  - No third-party deps: .xlsx is read with zipfile + ElementTree, an
    HTML-table ".xls" (common for government exports) with html.parser, and
    CSV with csv. A legacy binary .xls gets a clear "save as .xlsx" error.
  - National ID columns / tags are never read. Account and policy numbers are
    masked to their last 4 characters before they leave this module.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
_MAX_UNZIPPED_BYTES = 40 * 1024 * 1024


class ImportFormatError(ValueError):
    """The file can't be read as any supported format (message is user-facing)."""


# ─── small value helpers ─────────────────────────────────────────────────────


def _norm(s: str) -> str:
    s = str(s or "")
    s = re.sub(r"[\"'״׳`]", "", s)
    s = re.sub(r"[\s_]+", " ", s)
    return s.strip().lower()


def parse_number(raw) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip()
    if not s or s in {"-", "—"}:
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^\d.\-]", "", s.replace(",", ""))
    if s in {"", "-", ".", "-."}:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return -abs(v) if neg else v


def parse_pct(raw) -> float | None:
    """A management fee as a percent (0.22 means 0.22%).

    A bare value below 0.06 with no % sign is read as an Excel fraction
    (0.0022 -> 0.22%): no Israeli savings product charges under 0.06% as a
    percent, and Excel stores percent-formatted cells as fractions.
    """
    v = parse_number(raw)
    if v is None:
        return None
    if "%" not in str(raw) and 0 < v < 0.06:
        v = v * 100
    return round(v, 4)


_DATE_FORMATS = ("%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y", "%Y%m%d")


def parse_date(raw) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    # Excel serial day number (1900 system) in a date column.
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        n = float(s)
        if 20000 < n < 80000:
            return date(1899, 12, 30) + timedelta(days=int(n))
    s = s.split(" ")[0].split("T")[0]
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_period(raw) -> tuple[date | None, date | None]:
    """'01/01/2020 - 31/12/2026' (or 'עד') -> (start, end)."""
    if raw is None:
        return None, None
    parts = re.split(r"\s*(?:-|–|עד)\s*(?=\d)", str(raw).strip())
    if len(parts) == 2:
        return parse_date(parts[0]), parse_date(parts[1])
    return None, parse_date(raw)


def mask_ref(raw, *fallback_parts) -> str:
    """Last 4 characters behind ***; a stable short hash when there's no number."""
    text = str(raw or "").strip()
    if re.fullmatch(r"\*\*\*[0-9A-Za-z]{1,4}|#[0-9a-f]{6}", text):
        return text  # already masked (re-import / edit of an imported row)
    s = re.sub(r"[^0-9A-Za-z]", "", text)
    if s:
        return "***" + s[-4:]
    h = hashlib.sha1("|".join(str(p or "") for p in fallback_parts).encode()).hexdigest()
    return "#" + h[:6]


_KIND_KEYWORDS = (
    ("hishtalmut", ("השתלמות",)),
    ("gemel_invest", ("גמל להשקעה",)),
    ("managers_insurance", ("ביטוח מנהלים", "מנהלים")),
    ("pension", ("פנסי",)),
    ("gemel", ("גמל", "תגמולים", "קופ")),
)


def classify_kind(*texts) -> str:
    joined = " ".join(str(t or "") for t in texts)
    for kind, words in _KIND_KEYWORDS:
        if any(w in joined for w in words):
            return kind
    for kind in ("pension", "hishtalmut", "gemel_invest", "gemel", "managers_insurance"):
        if kind in joined.lower():
            return kind
    return "other"


def parse_fund_id(raw) -> str | None:
    """A public fund / track number: 3-8 digits, else None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s if s.isdigit() and 3 <= len(s) <= 8 else None


def _status_active(raw) -> bool | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if "לא פעיל" in s or s.lower() in {"inactive", "no", "false", "0"}:
        return False
    if "פעיל" in s or s.lower() in {"active", "yes", "true", "1"}:
        return True
    return None


# ─── tabular readers ─────────────────────────────────────────────────────────


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    if not letters:
        return 0
    n = 0
    for ch in letters.group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _read_xlsx(data: bytes) -> list[list[str]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ImportFormatError("הקובץ לא נפתח כקובץ Excel תקין.") from e
    if sum(i.file_size for i in zf.infolist()) > _MAX_UNZIPPED_BYTES:
        raise ImportFormatError("הקובץ גדול מדי.")
    names = zf.namelist()
    if not any(n.startswith("xl/worksheets/") for n in names):
        # A ZIP that isn't a workbook (e.g. the clearing house XML bundle).
        raise ImportFormatError("זה קובץ ZIP. יש לחלץ ממנו את קובץ ה-XML ולהעלות אותו.")
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        for si in root:
            shared.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t"))
    sheets = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
    if not sheets:
        raise ImportFormatError("לא נמצא גיליון בקובץ ה-Excel.")
    rows: list[list[str]] = []
    root = ET.fromstring(zf.read(sheets[0]))
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        cells: dict[int, str] = {}
        for c in row:
            if _local(c.tag) != "c":
                continue
            t = c.get("t")
            val = ""
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter() if _local(x.tag) == "t")
            else:
                v = next((x for x in c if _local(x.tag) == "v"), None)
                val = (v.text or "") if v is not None else ""
                if t == "s" and val.isdigit() and int(val) < len(shared):
                    val = shared[int(val)]
            cells[_col_index(c.get("r", ""))] = val
        if cells:
            width = max(cells) + 1
            rows.append([cells.get(i, "") for i in range(width)])
    return rows


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if any(self._row):
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1255"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_table(filename: str, data: bytes) -> list[list[str]]:
    """Any supported tabular file -> list of rows of strings."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImportFormatError("הקובץ גדול מ-5MB.")
    if data[:4] == b"PK\x03\x04":
        return _read_xlsx(data)
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ImportFormatError(
            "זה קובץ Excel בפורמט ישן (xls). יש לפתוח אותו ב-Excel ולשמור בשם כ-xlsx או CSV."
        )
    text = _decode(data)
    if "<table" in text[:200000].lower():
        p = _TableParser()
        p.feed(text)
        return p.rows
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]


# ─── header mapping ──────────────────────────────────────────────────────────

SAVINGS_ALIASES: dict[str, tuple[str, ...]] = {
    "provider": ("שם החברה המנהלת", "חברה מנהלת", "גוף מנהל", "שם הגוף המנהל", "שם יצרן", "יצרן", "חברה", "provider"),
    "kind_text": ("סוג מוצר", "סוג המוצר", "סוג קופה", "סוג תכנית", "סוג תוכנית", "kind"),
    "plan_name": ("שם תכנית", "שם התכנית", "שם תוכנית", "שם המוצר", "שם מוצר", "שם קופה", "plan name"),
    "account_ref": ("מספר פוליסה/חשבון", "מספר פוליסה / חשבון", "מספר חשבון", "מספר פוליסה", "מספר עמית", "account"),
    "track_name": ("מסלול השקעה", "שם מסלול", "מסלול", "track"),
    # V34: public fund / track number, links the account to monthly returns.
    "fund_id": (
        "קוד מסלול השקעה", "מספר מסלול השקעה", "קוד מסלול", "מספר מסלול",
        "מספר קופה", "קוד קופה", "מספר הקופה", "fund id",
    ),
    "status": ("סטטוס חשבון", "סטטוס", "מצב חשבון", "status"),
    "balance": ("סהכ חיסכון", "סך חיסכון", "סהכ יתרה", "יתרה צבורה", "חיסכון מצטבר", "סכום צבירה", "סך הכל חיסכון", "יתרה", "ערך פדיון", "balance"),
    "severance": ("יתרת פיצויים", "פיצויים", "severance"),
    "balance_date": ("תאריך נכונות", "נכון לתאריך", "תאריך עדכון", "תאריך ערך", "balance date"),
    "last_deposit_date": ("תאריך הפקדה אחרונה", "תאריך הפקדה", "last deposit date"),
    "monthly_deposit": ("הפקדה חודשית", "סכום הפקדה חודשית", "סכום הפקדה", "monthly deposit"),
    "fee_deposit": ("דמי ניהול מהפקדה", "דמי ניהול מהפקדות", "דנ מהפקדה", "fee deposit"),
    "fee_balance": ("דמי ניהול מצבירה", "דמי ניהול מחיסכון", "דמי ניהול מיתרה", "דנ מצבירה", "fee balance"),
    "opened": ("תאריך פתיחה", "תאריך הצטרפות", "תאריך התחלה", "opened"),
    "employer": ("שם מעסיק", "מעסיק", "employer"),
}

INSURANCE_ALIASES: dict[str, tuple[str, ...]] = {
    "main_branch": ("ענף ראשי", "ענף", "main branch"),
    "sub_branch": ("ענף משני", "ענף (משני)", "תת ענף", "sub branch"),
    "product_type": ("סוג מוצר", "סוג ביטוח", "מוצר", "product type"),
    "provider": ("חברת ביטוח", "שם חברה", "חברה", "מבטח", "provider"),
    "period": ("תקופת ביטוח", "תקופת הביטוח", "period"),
    "start": ("תאריך תחילה", "תחילת ביטוח", "תאריך התחלה", "start"),
    "end": ("תאריך סיום", "סיום ביטוח", "תאריך תום", "end"),
    "premium": ("פרמיה בשח", "פרמיה שנתית", "פרמיה חודשית", "סכום פרמיה", "פרמיה", "premium"),
    "premium_kind": ("סוג פרמיה", "premium period"),
    "policy_ref": ("מספר פוליסה", "פוליסה", "policy"),
    "plan_class": ("סיווג תכנית", "סיווג תוכנית", "סוג פוליסה", "plan class"),
}


def _map_headers(header: list[str], aliases: dict[str, tuple[str, ...]]) -> dict[str, int]:
    """Field -> column index. Exact alias match first, then longest contained alias."""
    found: dict[str, int] = {}
    normed = [_norm(h) for h in header]
    flat = [(field, _norm(a)) for field, al in aliases.items() for a in al]
    for idx, h in enumerate(normed):
        if not h:
            continue
        exact = [f for f, a in flat if a == h and f not in found]
        if exact:
            found[exact[0]] = idx
            continue
        contained = sorted(
            ((len(a), f) for f, a in flat if a in h and f not in found), reverse=True
        )
        if contained:
            found[contained[0][1]] = idx
    return found


def _find_header(rows: list[list[str]], aliases) -> tuple[int, dict[str, int]]:
    best = (-1, {})
    for i, row in enumerate(rows[:25]):
        m = _map_headers(row, aliases)
        if len(m) > len(best[1]):
            best = (i, m)
    if len(best[1]) < 2:
        raise ImportFormatError("לא זיהיתי את שורת הכותרות בקובץ.")
    return best


def detect_table_kind(rows: list[list[str]]) -> str:
    """'insurance' or 'savings' from the header vocabulary."""
    head = " ".join(_norm(c) for r in rows[:25] for c in r)
    if "ענף" in head or "פרמיה" in head or "premium" in head:
        return "insurance"
    return "savings"


def _cell(row: list[str], idx: int | None) -> str:
    if idx is None or idx >= len(row):
        return ""
    return str(row[idx]).strip()


def parse_savings_rows(rows: list[list[str]], source: str) -> tuple[list[dict], list[str]]:
    hdr_i, cols = _find_header(rows, SAVINGS_ALIASES)
    warnings: list[str] = []
    if "balance" not in cols:
        warnings.append("לא נמצאה עמודת יתרה; היתרות יישארו ריקות.")
    out: list[dict] = []
    for row in rows[hdr_i + 1 :]:
        g = lambda f: _cell(row, cols.get(f))  # noqa: E731
        provider = g("provider")
        if not provider and not g("account_ref"):
            continue
        if provider.startswith("סה") or provider.lower().startswith("total"):
            continue  # a totals row
        kind = classify_kind(g("kind_text"), g("plan_name"))
        out.append(
            {
                "kind": kind,
                "provider": provider or "לא ידוע",
                "account_ref": mask_ref(g("account_ref"), provider, kind, g("plan_name"), g("track_name")),
                "plan_name": g("plan_name") or g("kind_text") or None,
                "track_name": g("track_name") or None,
                "fund_id": parse_fund_id(g("fund_id")),
                "is_active": _status_active(g("status")),
                "balance_ils": parse_number(g("balance")),
                "severance_ils": parse_number(g("severance")),
                "balance_date": parse_date(g("balance_date")),
                "monthly_deposit_ils": parse_number(g("monthly_deposit")),
                "last_deposit_date": parse_date(g("last_deposit_date")),
                "fee_deposit_pct": parse_pct(g("fee_deposit")),
                "fee_balance_pct": parse_pct(g("fee_balance")),
                "opened_date": parse_date(g("opened")),
                "employer": g("employer") or None,
                "source": source,
            }
        )
    return out, warnings


def _premium_period(kind_text: str, header_text: str) -> str | None:
    t = f"{kind_text} {header_text}"
    if "חודש" in t or "monthly" in t.lower():
        return "monthly"
    if "שנת" in t or "annual" in t.lower():
        return "annual"
    if "חד פעמ" in t:
        return "one_time"
    return None


def parse_insurance_rows(rows: list[list[str]], source: str) -> tuple[list[dict], list[str]]:
    hdr_i, cols = _find_header(rows, INSURANCE_ALIASES)
    header = rows[hdr_i]
    premium_header = _cell(header, cols.get("premium"))
    warnings: list[str] = []
    assumed_monthly = False
    out: list[dict] = []
    for row in rows[hdr_i + 1 :]:
        g = lambda f: _cell(row, cols.get(f))  # noqa: E731
        provider = g("provider")
        if not provider and not g("policy_ref"):
            continue
        if provider.startswith("סה"):
            continue
        start, end = parse_period(g("period")) if "period" in cols else (None, None)
        start = parse_date(g("start")) or start
        end = parse_date(g("end")) or end
        period = _premium_period(g("premium_kind"), premium_header)
        if period is None and g("premium"):
            period, assumed_monthly = "monthly", True
        out.append(
            {
                "main_branch": g("main_branch") or None,
                "sub_branch": g("sub_branch") or None,
                "product_type": g("product_type") or None,
                "provider": provider or "לא ידוע",
                "policy_ref": mask_ref(g("policy_ref"), provider, g("main_branch"), g("product_type")),
                "plan_class": g("plan_class") or None,
                "start_date": start,
                "end_date": end,
                "premium_ils": parse_number(g("premium")),
                "premium_period": period,
                "source": source,
            }
        )
    if assumed_monthly:
        warnings.append("בקובץ לא כתוב אם הפרמיה חודשית או שנתית, אז הנחתי חודשית. אפשר לתקן בתצוגה המקדימה.")
    return out, warnings


# ─── clearing-house XML ──────────────────────────────────────────────────────

_ACCOUNT_TAGS = {"HeshbonOPolisa", "HESHBON-O-POLISA"}
_REF_TAGS = ("MISPAR-POLISA-O-HESHBON", "MisparPolisaOHeshbon")
_PROVIDER_TAGS = ("SHEM-YATZRAN", "ShemYatzran")
_TOTAL_TAGS = ("TOTAL-CHISACHON-MTZBR", "TotalChisachonMtzbr")
_SEVERANCE_TAGS = (
    "YITRAT-PITZUIM", "YitratPitzuim", "TOTAL-CHISACHON-PITZUIM", "ERECH-PIDYON-PITZUIM",
)
_YITRA_PART_TAGS = ("SACH-YITRA", "SachYitra")


def _first(el, names) -> str | None:
    for x in el.iter():
        if _local(x.tag) in names and (x.text or "").strip():
            return x.text.strip()
    return None


def _first_where(el, pred) -> str | None:
    for x in el.iter():
        t = _local(x.tag).upper()
        if pred(t) and (x.text or "").strip():
            return x.text.strip()
    return None


# V43: the per-deposit rows of the product file. In the unified clearing-house
# structure each <PerutHafkadotMetchilatShana> under <PirteiTaktziv> is one
# deposit since the start of the year: the salary month (CHODESH-SACHAR), the
# value date (TAARICH-ERECH-HAFKADA), the amount paid (SCHUM-HAFKADA-SHESHULAM),
# who paid it (SUG-MAFKID: 1 employee, 2 employer, 6 a transfer between funds)
# and the salary it was taken from (SACHAR-BERAMAT-HAFKADA). Some files wrap
# the rows in one container element, so both shapes are read.
_DEPOSIT_TAGS = {"PerutHafkadotMetchilatShana", "PERUT-HAFKADOT-METCHILAT-SHANA"}
MAX_DEPOSIT_ROWS = 600


def parse_month(raw) -> date | None:
    """'202609', '09/2026', '2026-09' or a full date -> the 1st of that month."""
    if raw is None:
        return None
    s = str(raw).strip()
    m = re.fullmatch(r"(\d{4})(\d{2})", s) or re.fullmatch(r"(\d{4})[-/.](\d{1,2})", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{4})", s)
        if m:
            y, mo = int(m.group(2)), int(m.group(1))
        else:
            d = parse_date(s)
            if d is None:
                return None
            y, mo = d.year, d.month
    if not (1 <= mo <= 12 and 1990 <= y <= 2100):
        return None
    return date(y, mo, 1)


def _has_amount(el) -> bool:
    return any("SCHUM" in _local(c.tag).upper() for c in el)


def _deposit_rows(acc) -> list[dict]:
    rows_el = []
    for el in acc.iter():
        if _local(el.tag) not in _DEPOSIT_TAGS:
            continue
        if _has_amount(el):
            rows_el.append(el)
        else:
            rows_el.extend(c for c in el if _has_amount(c))
    out = []
    for el in rows_el[:MAX_DEPOSIT_ROWS]:
        amount = parse_number(
            _first(el, ("SCHUM-HAFKADA-SHESHULAM",))
            or _first_where(el, lambda t: "SCHUM" in t and "HAFKADA" in t)
            or _first_where(el, lambda t: "SCHUM" in t)
        )
        if amount is None:
            continue
        out.append(
            {
                "salary_month": parse_month(_first_where(el, lambda t: "CHODESH" in t and ("SACHAR" in t or "MASKORET" in t))),
                "value_date": parse_date(_first_where(el, lambda t: "TAARICH" in t and "HAFKADA" in t)),
                "amount_ils": amount,
                "depositor": _first_where(el, lambda t: t in ("SUG-MAFKID", "SUG-HAMAFKID")),
                "component": _first_where(el, lambda t: t in ("SUG-HAFRASHA", "KOD-SUG-HAFRASHA")),
                "salary_ils": parse_number(_first_where(el, lambda t: "SACHAR" in t and "HAFKADA" in t)),
            }
        )
    return out


def parse_mislaka_xml(data: bytes) -> tuple[list[dict], list[str]]:
    if len(data) > MAX_UPLOAD_BYTES:
        raise ImportFormatError("הקובץ גדול מ-5MB.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ImportFormatError("קובץ ה-XML לא תקין.") from e
    parent = {c: p for p in root.iter() for c in p}

    def ancestor(el, name):
        while el in parent:
            el = parent[el]
            if _local(el.tag) == name:
                return el
        return None

    out: list[dict] = []
    missing: set[str] = set()
    for acc in root.iter():
        if _local(acc.tag) not in _ACCOUNT_TAGS:
            continue
        yatzran = ancestor(acc, "YeshutYatzran")
        mutzar = ancestor(acc, "Mutzar")
        provider = (_first(yatzran, _PROVIDER_TAGS) if yatzran is not None else None) or _first(acc, _PROVIDER_TAGS)
        name_texts = []
        for scope in (acc, mutzar):
            if scope is None:
                continue
            for x in scope.iter():
                t = _local(x.tag).upper()
                if "SHEM" in t and (x.text or "").strip():
                    name_texts.append(x.text.strip())
        plan = _first(acc, ("SHEM-TOCHNIT", "SHEM-MUTZAR", "SHEM-KUPA")) or (
            _first(mutzar, ("SHEM-TOCHNIT", "SHEM-MUTZAR", "SHEM-KUPA")) if mutzar is not None else None
        )
        total = parse_number(_first(acc, _TOTAL_TAGS))
        if total is None:
            parts = [parse_number(x.text) for x in acc.iter() if _local(x.tag) in _YITRA_PART_TAGS]
            parts = [p for p in parts if p is not None]
            total = sum(parts) if parts else None
        ref_raw = _first(acc, _REF_TAGS)
        track = _first_where(acc, lambda t: "MASLUL" in t and "SHEM" in t)
        row = {
            "kind": classify_kind(*name_texts),
            "provider": provider or "לא ידוע",
            "account_ref": mask_ref(ref_raw, provider, plan, track),
            "plan_name": plan,
            "track_name": track,
            "fund_id": parse_fund_id(
                _first_where(
                    acc,
                    lambda t: ("KOD" in t or "MISPAR" in t)
                    and ("MASLUL" in t or "KUPA" in t)
                    and "YATZRAN" not in t
                    and "MAASIK" not in t,
                )
            ),
            "is_active": _status_active(_first_where(acc, lambda t: "STATUS" in t)),
            "balance_ils": total,
            "severance_ils": parse_number(_first(acc, _SEVERANCE_TAGS)),
            "balance_date": parse_date(
                _first_where(acc, lambda t: "TAARICH" in t and any(k in t for k in ("NECHONUT", "ERECH", "IDKUN")))
            ),
            "monthly_deposit_ils": parse_number(
                _first_where(acc, lambda t: "HAFKADA" in t and ("SCHUM" in t or "SACH" in t) and "TAARICH" not in t)
            ),
            "last_deposit_date": parse_date(
                _first_where(acc, lambda t: "TAARICH" in t and "HAFKADA" in t)
            ),
            "fee_deposit_pct": parse_pct(_first_where(acc, lambda t: "DMEI-NIHUL" in t and "HAFKADA" in t)),
            "fee_balance_pct": parse_pct(
                _first_where(acc, lambda t: "DMEI-NIHUL" in t and any(k in t for k in ("TZVIRA", "CHISACHON", "MTZBR", "YITRA")))
            ),
            "opened_date": parse_date(
                _first_where(acc, lambda t: "TAARICH" in t and any(k in t for k in ("HITZTARFUT", "PTICHA", "TCHILA")))
            ),
            "employer": _first_where(acc, lambda t: "SHEM-MAASIK" in t),
            "source": "mislaka_xml",
        }
        deposits = _deposit_rows(acc)  # V43
        if deposits:
            row["deposits"] = deposits
            dates = [d["value_date"] for d in deposits if d["value_date"]]
            if dates:
                row["last_deposit_date"] = max(dates)
            # The monthly deposit is the whole latest month (employee + employer
            # + severance), not just the first row's part. Transfers don't count.
            months = [d["salary_month"] for d in deposits if d["salary_month"] and d["depositor"] != "6"]
            if months:
                last = max(months)
                row["monthly_deposit_ils"] = round(
                    sum(d["amount_ils"] for d in deposits if d["salary_month"] == last and d["depositor"] != "6"), 2
                )
        for f in ("balance_ils", "fee_deposit_pct", "fee_balance_pct", "opened_date"):
            if row[f] is None:
                missing.add(f)
        out.append(row)
    if not out:
        raise ImportFormatError("לא מצאתי חשבונות בקובץ ה-XML. כדאי לנסות את קובץ ה-Excel מאותו דוח.")
    warnings = []
    labels = {
        "balance_ils": "יתרה",
        "fee_deposit_pct": "דמי ניהול מהפקדה",
        "fee_balance_pct": "דמי ניהול מצבירה",
        "opened_date": "תאריך פתיחה",
    }
    if missing:
        warnings.append(
            "בחלק מהחשבונות לא מצאתי: " + ", ".join(labels[m] for m in sorted(missing)) + ". אפשר להשלים ידנית."
        )
    return out, warnings


# ─── entry point ─────────────────────────────────────────────────────────────


def parse_upload(filename: str, data: bytes, hint: str | None = None) -> dict:
    """Detect the file type and parse it.

    Returns {"kind": "savings"|"insurance", "rows": [...], "warnings": [...],
    "source": "..."}. hint ("savings"/"insurance") overrides detection for
    tabular files.
    """
    name = (filename or "").lower()
    head = data[:200].lstrip()
    if name.endswith(".xml") or head.startswith(b"<?xml") or head.startswith(b"<Mimshak"):
        rows, warnings = parse_mislaka_xml(data)
        return {"kind": "savings", "rows": rows, "warnings": warnings, "source": "mislaka_xml"}
    if name.endswith(".zip"):
        raise ImportFormatError("זה קובץ ZIP. יש לחלץ ממנו את קובץ ה-XML (בסיסמה שהמסלקה מציגה) ולהעלות אותו.")
    table = read_table(filename, data)
    kind = hint if hint in ("savings", "insurance") else detect_table_kind(table)
    if kind == "insurance":
        rows, warnings = parse_insurance_rows(table, "har_habituach")
        return {"kind": kind, "rows": rows, "warnings": warnings, "source": "har_habituach"}
    rows, warnings = parse_savings_rows(table, "mislaka_excel")
    return {"kind": kind, "rows": rows, "warnings": warnings, "source": "mislaka_excel"}


SAVINGS_TEMPLATE_HEADER = [
    "סוג מוצר", "שם החברה המנהלת", "מספר חשבון", "מסלול השקעה", "סטטוס", "יתרה",
    "פיצויים", "תאריך נכונות", "הפקדה חודשית", "תאריך הפקדה אחרונה",
    "דמי ניהול מהפקדה", "דמי ניהול מצבירה", "תאריך פתיחה", "שם מעסיק",
]
INSURANCE_TEMPLATE_HEADER = [
    "ענף ראשי", "ענף משני", "סוג מוצר", "חברה", "מספר פוליסה", "סיווג תכנית",
    "תאריך תחילה", "תאריך סיום", "פרמיה", "סוג פרמיה",
]


def template_csv(kind: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    if kind == "insurance":
        w.writerow(INSURANCE_TEMPLATE_HEADER)
        w.writerow(["ביטוח בריאות", "ניתוחים", "פרט", "חברה לדוגמה", "12345678", "פרט", "01/01/2025", "31/12/2027", "120", "חודשית"])
    else:
        w.writerow(SAVINGS_TEMPLATE_HEADER)
        w.writerow(["קרן השתלמות", "חברה לדוגמה", "1234567", "מסלול מניות", "פעיל", "45000", "", "30/11/2026", "1500", "01/11/2026", "0", "0.6", "01/07/2026", "מעסיק לדוגמה"])
    return "﻿" + buf.getvalue()  # BOM so Excel opens Hebrew correctly
