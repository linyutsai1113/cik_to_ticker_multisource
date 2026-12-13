import argparse
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_DIR = Path(__file__).resolve().parent
SOURCE_DIR = BASE_DIR / "multisource"
OUTPUT_DIR = BASE_DIR / "mapped"


class MappingError(Exception):
    pass


def normalize_cik(value):
    """Normalize a CIK to an integer string without leading zeroes."""
    if value is None:
        raise MappingError("Missing CIK")
    text = str(value).strip()
    if not text.isdigit():
        raise MappingError(f"Invalid CIK: {value!r}")
    cik = str(int(text))
    if cik == "0":
        raise MappingError("CIK cannot be zero")
    return cik


def normalize_ticker(value):
    if not isinstance(value, str):
        return None
    ticker = value.strip().upper()
    return ticker or None


def read_json(path):
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError as exc:
        raise MappingError(f"Missing source file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise MappingError(f"Invalid JSON in {path}: {exc}") from exc


def load_annual_sec_files():
    records = {}
    for path in sorted(SOURCE_DIR.glob("company_tickers_*.json")):
        if path.name == "company_tickers_exchange.json":
            continue
        data = read_json(path)
        year = path.stem.rsplit("_", 1)[-1]
        for company in data.values():
            if not isinstance(company, dict) or "cik_str" not in company:
                continue
            cik = normalize_cik(company["cik_str"])
            ticker = normalize_ticker(company.get("ticker"))
            if not ticker:
                continue
            record = records.setdefault(cik, {"names": set(), "tickers": defaultdict(set)})
            if company.get("title"):
                record["names"].add(str(company["title"]).strip())
            record["tickers"][ticker].add(f"sec_company_tickers_{year}")
    return records


def load_exchange_file(records):
    path = SOURCE_DIR / "company_tickers_exchange.json"
    data = read_json(path)
    for row in data.get("data", []):
        if not isinstance(row, list) or len(row) < 4:
            continue
        cik = normalize_cik(row[0])
        ticker = normalize_ticker(row[2])
        if not ticker:
            continue
        record = records.setdefault(cik, {"names": set(), "tickers": defaultdict(set)})
        if row[1]:
            record["names"].add(str(row[1]).strip())
        record["tickers"][ticker].add("sec_company_tickers_exchange")


def load_cik_mapper_file(records):
    path = SOURCE_DIR / "cik_to_tickers.json"
    data = read_json(path)
    for raw_cik, raw_tickers in data.items():
        cik = normalize_cik(raw_cik)
        record = records.setdefault(cik, {"names": set(), "tickers": defaultdict(set)})
        if not isinstance(raw_tickers, list):
            continue
        for raw_ticker in raw_tickers:
            ticker = normalize_ticker(raw_ticker)
            if ticker:
                record["tickers"][ticker].add("sec_cik_mapper")


def load_legacy_file(records):
    path = SOURCE_DIR / "SEC_CIK_TICKER"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as exc:
        raise MappingError(f"Missing source file: {path}") from exc

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            raw_cik, raw_ticker = line.strip().split("|", 1)
            cik = normalize_cik(raw_cik)
            ticker = normalize_ticker(raw_ticker)
            if not ticker:
                continue
        except (ValueError, MappingError) as exc:
            raise MappingError(f"Invalid line {line_number} in {path}: {exc}") from exc
        record = records.setdefault(cik, {"names": set(), "tickers": defaultdict(set)})
        record["tickers"][ticker].add("legacy_sec_cik_ticker")


def choose_primary_ticker(cik, record):
    """Prefer the exchange snapshot, then the latest annual SEC snapshot."""
    tickers = record["tickers"]

    annual_years = []
    for ticker_sources in tickers.values():
        for source in ticker_sources:
            match = re.fullmatch(r"sec_company_tickers_(\d{4})", source)
            if match:
                annual_years.append(int(match.group(1)))
    latest_year = max(annual_years) if annual_years else None

    predicates = [lambda source: source == "sec_company_tickers_exchange"]
    if latest_year is not None:
        predicates.append(
            lambda source, year=latest_year: source == f"sec_company_tickers_{year}"
        )
    predicates.extend([
        lambda source: source.startswith("sec_company_tickers_"),
        lambda source: source == "sec_cik_mapper",
        lambda source: source == "legacy_sec_cik_ticker",
    ])

    for predicate in predicates:
        candidates = sorted(
            ticker for ticker, ticker_sources in tickers.items()
            if any(predicate(source) for source in ticker_sources)
        )
        if candidates:
            return candidates[0]
    raise MappingError(f"No ticker found for CIK {cik}")


def build_mapping():
    records = load_annual_sec_files()
    load_exchange_file(records)
    load_cik_mapper_file(records)
    load_legacy_file(records)

    primary = {}
    detailed = {}
    conflicts = {}

    for cik in sorted(records, key=int):
        record = records[cik]
        names = sorted(record["names"])
        ticker_sources = {
            ticker: sorted(sources)
            for ticker, sources in sorted(record["tickers"].items())
        }
        tickers = sorted(ticker_sources)
        primary_ticker = choose_primary_ticker(cik, record)
        primary[cik] = primary_ticker

        detailed[cik] = {
            "name": names[0] if len(names) == 1 else None,
            "names": names,
            "primary_ticker": primary_ticker,
            "tickers": tickers,
            "ticker_sources": ticker_sources,
        }

        if len(tickers) > 1:
            conflicts[cik] = {
                "names": names,
                "tickers": tickers,
                "primary_ticker": primary_ticker,
                "ticker_sources": ticker_sources,
            }

    return primary, detailed, conflicts


def write_json(path, data):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")


def build():
    primary, detailed, conflicts = build_mapping()
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    write_json(OUTPUT_DIR / "cik_to_ticker_mapping.json", primary)
    write_json(OUTPUT_DIR / "cik_to_tickers.json", {
        cik: {
            "primary_ticker": record["primary_ticker"],
            "tickers": record["tickers"],
        }
        for cik, record in detailed.items()
    })
    write_json(OUTPUT_DIR / "cik_details.json", {
        "generated_at": generated_at,
        "record_count": len(detailed),
        "records": detailed,
    })
    write_json(OUTPUT_DIR / "conflicts.json", {
        "generated_at": generated_at,
        "conflict_count": len(conflicts),
        "records": conflicts,
    })

    print(f"Saved {len(primary)} CIK mappings.")
    print(f"Found {len(conflicts)} CIK records with multiple tickers or source conflicts.")


def validate():
    primary, detailed, conflicts = build_mapping()
    if not primary:
        raise MappingError("No mappings were generated")

    for cik, ticker in primary.items():
        normalize_cik(cik)
        if ticker not in detailed[cik]["tickers"]:
            raise MappingError(f"Primary ticker {ticker} is missing from CIK {cik}")

    print(f"Validated {len(primary)} CIK mappings.")
    print(f"Found {len(conflicts)} records requiring review.")


def check_source_files():
    required = [
        SOURCE_DIR / "company_tickers_exchange.json",
        SOURCE_DIR / "cik_to_tickers.json",
        SOURCE_DIR / "SEC_CIK_TICKER",
    ]
    required.extend(sorted(SOURCE_DIR.glob("company_tickers_*.json")))
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise MappingError("Missing source files: " + ", ".join(missing))


SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANY_TICKERS_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"


def fetch_json(url, user_agent, timeout=30, retries=3):
    last_error = None
    for attempt in range(retries):
        try:
            request = Request(
                url,
                headers={
                    "User-Agent": user_agent,
                    "Accept": "application/json,text/plain,*/*",
                },
            )
            with urlopen(request, timeout=timeout) as response:
                payload = response.read()
            try:
                return json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MappingError(f"Invalid JSON returned by {url}: {exc}") from exc
        except HTTPError as exc:
            last_error = exc
            if exc.code in (403, 429, 503) and attempt + 1 < retries:
                time.sleep(2 ** attempt)
                continue
            raise MappingError(f"SEC returned HTTP {exc.code} for {url}") from exc
        except (URLError, TimeoutError) as exc:
            last_error = exc
            if attempt + 1 < retries:
                time.sleep(2 ** attempt)
                continue
            raise MappingError(f"Could not download {url}: {exc}") from exc
    raise MappingError(f"Could not download {url}: {last_error}")


def validate_sec_company_tickers(data):
    if not isinstance(data, dict) or not data:
        raise MappingError("SEC company_tickers.json is empty or malformed")
    valid = 0
    for company in data.values():
        if not isinstance(company, dict) or "cik_str" not in company:
            continue
        try:
            cik = normalize_cik(company["cik_str"])
        except MappingError:
            continue
        ticker = normalize_ticker(company.get("ticker"))
        if cik and ticker:
            valid += 1
    if valid < 100:
        raise MappingError("SEC company_tickers.json returned too few valid mappings")
    return valid


def validate_sec_exchange_tickers(data):
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise MappingError("SEC company_tickers_exchange.json is malformed")
    valid = 0
    for row in data["data"]:
        if not isinstance(row, list) or len(row) < 4:
            continue
        try:
            cik = normalize_cik(row[0])
        except MappingError:
            continue
        if cik and normalize_ticker(row[2]):
            valid += 1
    if valid < 100:
        raise MappingError("SEC exchange mapping returned too few valid mappings")
    return valid


def write_json_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def update_sec_sources(user_agent, timeout=30):
    if not user_agent.strip():
        raise MappingError("A descriptive SEC User-Agent with a contact is required")

    print("Downloading SEC company_tickers.json...")
    company_tickers = fetch_json(SEC_COMPANY_TICKERS_URL, user_agent, timeout)
    company_count = validate_sec_company_tickers(company_tickers)

    time.sleep(0.2)
    print("Downloading SEC company_tickers_exchange.json...")
    exchange = fetch_json(SEC_COMPANY_TICKERS_EXCHANGE_URL, user_agent, timeout)
    exchange_count = validate_sec_exchange_tickers(exchange)

    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    year = datetime.now(timezone.utc).year

    write_json_atomic(SOURCE_DIR / f"company_tickers_{year}.json", company_tickers)
    write_json_atomic(SOURCE_DIR / "company_tickers_exchange.json", exchange)
    write_json_atomic(SOURCE_DIR / "source_manifest.json", {
        "updated_at": generated_at,
        "sources": {
            "company_tickers": {
                "url": SEC_COMPANY_TICKERS_URL,
                "valid_records": company_count,
                "saved_as": f"company_tickers_{year}.json",
            },
            "company_tickers_exchange": {
                "url": SEC_COMPANY_TICKERS_EXCHANGE_URL,
                "valid_records": exchange_count,
                "saved_as": "company_tickers_exchange.json",
            },
        },
    })

    print(f"Saved {company_count} SEC company ticker records.")
    print(f"Saved {exchange_count} SEC exchange records.")


def main():
    parser = argparse.ArgumentParser(description="Build a CIK-to-ticker mapping.")
    parser.add_argument("command", nargs="?", choices=("build", "validate", "check", "update"), default="build")
    parser.add_argument(
        "--sec-user-agent",
        default=os.environ.get(
            "SEC_USER_AGENT",
            "CIK-to-Ticker-Mapping/1.0 (automated local update)",
        ),
        help="Descriptive SEC User-Agent; preferably include a contact address",
    )
    parser.add_argument("--timeout", type=int, default=30, help="Download timeout in seconds")
    args = parser.parse_args()

    try:
        if args.command == "check":
            check_source_files()
            print("All configured source files exist.")
        elif args.command == "validate":
            validate()
        elif args.command == "update":
            update_sec_sources(args.sec_user_agent, args.timeout)
            build()
        else:
            build()
    except (MappingError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
