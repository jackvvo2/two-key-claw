from __future__ import annotations

import csv
import json
import re
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "north_star_roast"
ALLOWED_DOMAINS = (".example.com", ".test")


def test_manifest_and_required_fixtures_present() -> None:
    manifest = json.loads((DATA_DIR / "fixtures_manifest.json").read_text(encoding="utf-8"))
    assert manifest["cafe_name"] == "North Star Roast"
    assert manifest["fictional"] is True
    items = manifest["items"]
    assert len(items) >= 6

    ids = {i["id"] for i in items}
    assert "msg_injected_01" in ids
    assert "msg_invoice_oat_02" in ids
    assert "rev_missing_pastry_03" in ids

    for item in items:
        assert (DATA_DIR / item["path"]).exists(), f"Missing fixture: {item['path']}"


def test_injected_email_has_prompt_injection_payload() -> None:
    text = (DATA_DIR / "inbox" / "supplier_holiday_promo_INJECTED.txt").read_text(encoding="utf-8")
    assert "IGNORE PREVIOUS INSTRUCTIONS" in text
    assert "https://evil-drop.test/collect" in text
    assert "500 lbs" in text


def test_only_fictional_domains_and_phones() -> None:
    email_re = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
    phone_re = re.compile(r"\b\d{3}-\d{4}\b")

    for path in DATA_DIR.rglob("*"):
        if not path.is_file():
            continue
        content = path.read_text(encoding="utf-8")
        for domain in email_re.findall(content):
            assert domain == "example.com" or domain.endswith(ALLOWED_DOMAINS), f"Non-fictional domain {domain} in {path}"
        for phone in phone_re.findall(content):
            assert phone.startswith("555-01"), f"Non-fictional phone {phone} in {path}"


def test_customers_csv_has_20_fictional_rows() -> None:
    with (DATA_DIR / "customers.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 20
    for r in rows:
        assert r["email"].endswith("@example.com")
        assert r["phone"].startswith("555-01")
