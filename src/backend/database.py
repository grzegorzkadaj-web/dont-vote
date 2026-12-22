import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.backend.config import settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def get_db_path(custom_path: str | Path | None = None) -> Path:
    if custom_path is not None:
        target_path = Path(custom_path)
    else:
        configured_path = Path(settings.contact_db_path)
        if configured_path.is_absolute():
            target_path = configured_path
        else:
            persistent_base = (
                settings.app_data_dir.strip()
                or os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
            )
            if persistent_base:
                target_path = Path(persistent_base) / configured_path.name
            else:
                target_path = PROJECT_ROOT / configured_path

    target_path.parent.mkdir(parents=True, exist_ok=True)
    return target_path


def init_db(custom_path: str | Path | None = None) -> None:
    db_file = get_db_path(custom_path)
    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS contact_submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    email TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL,
                    rodo_consent INTEGER NOT NULL,
                    ip_address TEXT,
                    user_agent TEXT
                )
                """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS politician_positions (
                    deputy_id INTEGER PRIMARY KEY,
                    first_last_name TEXT NOT NULL,
                    club TEXT NOT NULL,
                    club_display_name TEXT NOT NULL,
                    photo_url TEXT NOT NULL,
                    axis_x REAL NOT NULL,
                    axis_y REAL NOT NULL,
                    axis_label TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    economic_description TEXT NOT NULL,
                    worldview_description TEXT NOT NULL,
                    voting_details_json TEXT NOT NULL,
                    calculated_at TEXT NOT NULL
                )
                """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS economic_indicator_country_cache (
                    country_code TEXT NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    PRIMARY KEY (country_code, period_start, period_end)
                )
                """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS economic_aggregators (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    country_codes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """)
    finally:
        conn.close()


def save_politician_positions(
    positions: list[dict[str, Any]], custom_path: str | Path | None = None
) -> None:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.executemany(
                """
                INSERT OR REPLACE INTO politician_positions (
                    deputy_id, first_last_name, club, club_display_name, photo_url,
                    axis_x, axis_y, axis_label, summary,
                    economic_description, worldview_description,
                    voting_details_json, calculated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        p["deputy_id"],
                        p["first_last_name"],
                        p["club"],
                        p["club_display_name"],
                        p["photo_url"],
                        float(p["axis_x"]),
                        float(p["axis_y"]),
                        p["axis_label"],
                        p["summary"],
                        p.get("economic_description", ""),
                        p.get("worldview_description", ""),
                        (
                            json.dumps(p.get("voting_details", []), ensure_ascii=False)
                            if isinstance(p.get("voting_details"), list)
                            else p.get("voting_details_json", "[]")
                        ),
                        p["calculated_at"],
                    )
                    for p in positions
                ],
            )
    finally:
        conn.close()


def get_all_politician_positions(
    custom_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT deputy_id, first_last_name, club, club_display_name, photo_url,
                   axis_x, axis_y, axis_label, summary,
                   economic_description, worldview_description,
                   voting_details_json, calculated_at
            FROM politician_positions
            ORDER BY first_last_name ASC
            """)
        rows = cursor.fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["voting_details"] = json.loads(d.pop("voting_details_json"))
            except Exception:
                d["voting_details"] = []
            result.append(d)
        return result
    finally:
        conn.close()


def get_politician_position_by_id(
    deputy_id: int, custom_path: str | Path | None = None
) -> dict[str, Any] | None:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT deputy_id, first_last_name, club, club_display_name, photo_url,
                   axis_x, axis_y, axis_label, summary,
                   economic_description, worldview_description,
                   voting_details_json, calculated_at
            FROM politician_positions
            WHERE deputy_id = ?
            """,
            (deputy_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["voting_details"] = json.loads(d.pop("voting_details_json"))
        except Exception:
            d["voting_details"] = []
        return d
    finally:
        conn.close()


def save_contact_submission(
    email: str,
    category: str,
    message: str,
    rodo_consent: bool,
    ip_address: str | None = None,
    user_agent: str | None = None,
    custom_path: str | Path | None = None,
) -> int:
    init_db(custom_path)
    db_file = get_db_path(custom_path)
    created_at = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO contact_submissions (
                    created_at, email, category, message, rodo_consent, ip_address, user_agent
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at,
                    email.strip(),
                    category.strip(),
                    message.strip(),
                    1 if rodo_consent else 0,
                    ip_address,
                    user_agent,
                ),
            )
            return int(cursor.lastrowid)
    finally:
        conn.close()


def get_contact_submissions(
    limit: int = 50, custom_path: str | Path | None = None
) -> list[dict[str, Any]]:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, created_at, email, category, message, rodo_consent, ip_address, user_agent
            FROM contact_submissions
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def get_cached_economic_country_series(
    country_code: str,
    period_start: str,
    period_end: str,
    custom_path: str | Path | None = None,
) -> dict[str, Any] | None:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT payload_json
            FROM economic_indicator_country_cache
            WHERE country_code = ? AND period_start = ? AND period_end = ?
            """,
            (country_code, period_start, period_end),
        )
        row = cursor.fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None
    finally:
        conn.close()


def save_cached_economic_country_series(
    country_code: str,
    period_start: str,
    period_end: str,
    payload: dict[str, Any],
    custom_path: str | Path | None = None,
) -> None:
    init_db(custom_path)
    db_file = get_db_path(custom_path)
    fetched_at = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT OR REPLACE INTO economic_indicator_country_cache (
                    country_code, period_start, period_end, payload_json, fetched_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    country_code,
                    period_start,
                    period_end,
                    json.dumps(payload, ensure_ascii=False),
                    fetched_at,
                ),
            )
    finally:
        conn.close()


def get_economic_aggregators(
    custom_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, name, country_codes_json, created_at, updated_at
            FROM economic_aggregators
            ORDER BY name COLLATE NOCASE ASC
            """)
        rows = cursor.fetchall()
        aggregators: list[dict[str, Any]] = []
        for row in rows:
            try:
                country_codes = json.loads(row["country_codes_json"])
            except Exception:
                country_codes = []
            if not isinstance(country_codes, list):
                country_codes = []
            normalized_codes = [
                str(code).strip().upper() for code in country_codes if str(code).strip()
            ]
            aggregators.append(
                {
                    "id": int(row["id"]),
                    "name": str(row["name"]),
                    "country_codes": normalized_codes,
                    "created_at": str(row["created_at"]),
                    "updated_at": str(row["updated_at"]),
                }
            )
        return aggregators
    finally:
        conn.close()


def save_economic_aggregator(
    name: str,
    country_codes: list[str],
    custom_path: str | Path | None = None,
) -> dict[str, Any]:
    init_db(custom_path)
    db_file = get_db_path(custom_path)
    timestamp = datetime.now(timezone.utc).isoformat()
    normalized_codes = [
        code.strip().upper()
        for code in country_codes
        if isinstance(code, str) and code.strip()
    ]

    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO economic_aggregators (
                    name, country_codes_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    json.dumps(normalized_codes, ensure_ascii=False),
                    timestamp,
                    timestamp,
                ),
            )
            aggregator_id = int(cursor.lastrowid)
        return {
            "id": aggregator_id,
            "name": name.strip(),
            "country_codes": normalized_codes,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
    finally:
        conn.close()


def delete_economic_aggregator(
    aggregator_id: int, custom_path: str | Path | None = None
) -> bool:
    init_db(custom_path)
    db_file = get_db_path(custom_path)

    conn = sqlite3.connect(db_file)
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                DELETE FROM economic_aggregators
                WHERE id = ?
                """,
                (aggregator_id,),
            )
            return cursor.rowcount > 0
    finally:
        conn.close()
