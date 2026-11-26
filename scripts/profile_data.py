"""Profile every CSV in data/raw/ and data/client_records/ with DuckDB.

Reports what is in the files only: no cleaning, no business interpretation.
Every column is read as raw text (all_varchar) so that formats are seen exactly
as exported, then numeric / date characteristics are measured on that text.

Usage (from repo root, venv active):
    python scripts/profile_data.py
Writes docs/data_profile.md.
"""

from __future__ import annotations

import itertools
import re
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA_DIRS = [ROOT / "data" / "raw", ROOT / "data" / "client_records"]
OUT = ROOT / "docs" / "data_profile.md"

# Strings that commonly stand in for "missing". Counted, not interpreted.
PLACEHOLDERS = ["null", "none", "n/a", "na", "nan", "-", "?"]

# A column is treated as date/time-like if most of its non-blank values match one
# of these character shapes (9 = digit). Shapes are reported verbatim.
DATE_SHAPE_RE = re.compile(
    r"^(9{4}[-/.]9{1,2}([-/.]9{1,2})?|9{1,2}[-/.]9{1,2}[-/.]9{2,4})"  # date part
    r"([ T]9{1,2}:9{2}(:9{2})?(\.9+)?)?"                              # time part
    r"(Z|[+-]9{2}:?9{2})?$"                                           # zone
)
EPOCH_NAME_HINT = re.compile(r"(created|date|time|_at$|timestamp)", re.I)

# strptime formats tried (in order) to compute min/max for date-like columns.
DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m", "%d.%m.%Y", "%d/%m/%Y",
    "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d",
]


def q(name: str) -> str:
    """Quote an identifier for DuckDB."""
    return '"' + name.replace('"', '""') + '"'


def shape(value: str) -> str:
    """Character shape of a value: digits -> 9, letters -> A (except T/Z kept)."""
    out = []
    for ch in value:
        if ch.isdigit():
            out.append("9")
        elif ch.isalpha():
            out.append(ch if ch in "TZ" else "A")
        else:
            out.append(ch)
    return "".join(out)


def md_escape(v) -> str:
    s = "" if v is None else str(v)
    return s.replace("|", "\\|").replace("\n", "\\n")


def profile_file(con: duckdb.DuckDBPyConnection, path: Path) -> dict:
    rel = path.relative_to(ROOT).as_posix()
    con.execute("DROP TABLE IF EXISTS t")
    con.execute("DROP TABLE IF EXISTS reject_errors")
    con.execute("DROP TABLE IF EXISTS reject_scans")
    con.execute(
        f"""
        CREATE TABLE t AS
        SELECT * FROM read_csv(?, header=true, all_varchar=true, auto_detect=true,
                               store_rejects=true)
        """,
        [str(path)],
    )
    rejects = con.execute(
        "SELECT line, error_type, csv_line FROM reject_errors ORDER BY line"
    ).fetchall()

    raw_bytes = path.read_bytes()
    raw_text = raw_bytes.decode("utf-8", errors="replace")
    raw_lines = raw_text.splitlines()
    file_info = {
        "bytes": len(raw_bytes),
        "utf8_bom": raw_bytes.startswith(b"\xef\xbb\xbf"),
        "line_endings": "CRLF" if b"\r\n" in raw_bytes else "LF",
        "physical_lines": len(raw_lines),
        "header": raw_lines[0] if raw_lines else "",
    }

    cols = [r[0] for r in con.execute("DESCRIBE t").fetchall()]
    n = con.execute("SELECT count(*) FROM t").fetchone()[0]

    col_stats = []
    for c in cols:
        qc = q(c)
        nulls, ws_only, padded, distinct = con.execute(
            f"""
            SELECT count(*) FILTER (WHERE {qc} IS NULL),
                   count(*) FILTER (WHERE {qc} IS NOT NULL AND trim({qc}) = ''),
                   count(*) FILTER (WHERE {qc} IS NOT NULL AND trim({qc}) <> ''
                                     AND {qc} <> trim({qc})),
                   count(DISTINCT {qc})
            FROM t
            """
        ).fetchone()
        placeholder = con.execute(
            f"SELECT count(*) FROM t WHERE lower(trim({qc})) IN "
            f"({', '.join('?' for _ in PLACEHOLDERS)})",
            PLACEHOLDERS,
        ).fetchone()[0]
        nonblank = con.execute(
            f"SELECT {qc} FROM t WHERE {qc} IS NOT NULL AND trim({qc}) <> ''"
        ).fetchall()
        values = [r[0] for r in nonblank]

        # Shapes of the values (digits/letters masked), with counts + examples.
        shapes: dict[str, list] = {}
        for v in values:
            s = shape(v.strip())
            entry = shapes.setdefault(s, [0, []])
            entry[0] += 1
            if len(entry[1]) < 3 and v not in entry[1]:
                entry[1].append(v)

        # Numeric characteristics (on raw text, trimmed).
        num_ok, num_bad, num_min, num_max = con.execute(
            f"""
            SELECT count(*) FILTER (WHERE TRY_CAST(trim({qc}) AS DOUBLE) IS NOT NULL),
                   count(*) FILTER (WHERE trim({qc}) <> ''
                                     AND TRY_CAST(trim({qc}) AS DOUBLE) IS NULL),
                   min(TRY_CAST(trim({qc}) AS DOUBLE)),
                   max(TRY_CAST(trim({qc}) AS DOUBLE))
            FROM t WHERE {qc} IS NOT NULL
            """
        ).fetchone()
        bad_num_examples = [
            r[0]
            for r in con.execute(
                f"""
                SELECT DISTINCT {qc} FROM t
                WHERE trim({qc}) <> '' AND TRY_CAST(trim({qc}) AS DOUBLE) IS NULL
                LIMIT 5
                """
            ).fetchall()
        ]
        dec_places = sorted(
            {len(v.strip().split(".")[1]) if "." in v else 0 for v in values
             if _is_number(v)}
        )

        date_like_count = sum(cnt for s, (cnt, _) in shapes.items() if DATE_SHAPE_RE.match(s))
        is_date = bool(values) and date_like_count / len(values) >= 0.5
        is_epoch = (
            not is_date
            and bool(values)
            and EPOCH_NAME_HINT.search(c) is not None
            and all(re.fullmatch(r"\d{10}", v.strip()) for v in values)
        )
        is_numeric = bool(values) and not is_date and num_ok / len(values) >= 0.5

        date_info = None
        if is_date:
            date_info = _date_min_max(values)
        elif is_epoch:
            ints = [int(v) for v in values]
            date_info = {
                "parsed": len(ints),
                "unparsed": 0,
                "min": f"{min(ints)} (= {datetime.fromtimestamp(min(ints), timezone.utc):%Y-%m-%d %H:%M:%S} UTC if Unix seconds)",
                "max": f"{max(ints)} (= {datetime.fromtimestamp(max(ints), timezone.utc):%Y-%m-%d %H:%M:%S} UTC if Unix seconds)",
                "formats": {"10-digit integer": len(ints)},
            }

        # Low-cardinality text columns: list distinct values (spots case/spelling variants).
        distinct_values = None
        if not is_date and not is_epoch and not is_numeric and 0 < distinct <= 15:
            distinct_values = con.execute(
                f"SELECT {qc}, count(*) FROM t GROUP BY 1 ORDER BY 2 DESC, 1"
            ).fetchall()

        col_stats.append(
            dict(
                name=c, nulls=nulls, ws_only=ws_only, padded=padded,
                placeholder=placeholder, distinct=distinct, shapes=shapes,
                kind="date/time" if is_date else "epoch-int" if is_epoch
                else "numeric" if is_numeric else "text",
                num_ok=num_ok, num_bad=num_bad, num_min=num_min, num_max=num_max,
                bad_num_examples=bad_num_examples, dec_places=dec_places,
                date_info=date_info, distinct_values=distinct_values,
            )
        )

    measure_cols = {cs["name"] for cs in col_stats if is_measure(cs)}
    keys = _key_analysis(con, cols, n, measure_cols)
    # Rows that are an exact copy of an earlier row (count beyond the first copy).
    full_dupes = con.execute(
        "SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM t)) FROM t"
    ).fetchone()[0]

    return dict(path=rel, n=n, cols=cols, file_info=file_info, rejects=rejects,
                col_stats=col_stats, keys=keys, full_dupes=full_dupes)


def _is_number(v: str) -> bool:
    try:
        float(v.strip())
        return True
    except ValueError:
        return False


def _date_min_max(values: list[str]) -> dict:
    parsed, unparsed, formats = [], [], {}
    for v in values:
        s = v.strip()
        for fmt in DATE_FORMATS:
            try:
                d = datetime.strptime(s, fmt)
            except ValueError:
                continue
            parsed.append((d, s))
            formats[fmt] = formats.get(fmt, 0) + 1
            break
        else:
            unparsed.append(s)
    info = {"parsed": len(parsed), "unparsed": len(unparsed), "formats": formats,
            "unparsed_examples": sorted(set(unparsed))[:5]}
    if parsed:
        lo = min(parsed)
        hi = max(parsed)
        info["min"] = f"{lo[1]}"
        info["max"] = f"{hi[1]}"
    return info


MEASURE_NAME_RE = re.compile(
    r"(amount|fee|net|price|cost|rate|hours|quantity|discount|minutes)", re.I)


def is_measure(cs: dict) -> bool:
    """Columns excluded from key search: numeric with decimals, or measure-like names.
    Purely mechanical, so a coincidentally unique amount is not offered as a key."""
    if cs["kind"] == "numeric" and any(d > 0 for d in cs["dec_places"]):
        return True
    return MEASURE_NAME_RE.search(cs["name"]) is not None and cs["kind"] == "numeric"


def _minimal_combos(con, cols: list[str], source: str, target: int) -> list[tuple]:
    combos: list[tuple] = []
    for size in (1, 2, 3):
        for combo in itertools.combinations(cols, size):
            if any(set(c) <= set(combo) for c in combos):
                continue
            expr = ", ".join(q(c) for c in combo)
            nn = " AND ".join(f"{q(c)} IS NOT NULL" for c in combo)
            d, full = con.execute(
                f"SELECT (SELECT count(*) FROM (SELECT DISTINCT {expr} FROM {source} "
                f"WHERE {nn})), (SELECT count(*) FROM {source} WHERE {nn})"
            ).fetchone()
            if d == target and full == target:
                combos.append(combo)
        if combos:
            break
    return combos


def _key_analysis(con, cols: list[str], n: int, measure_cols: set[str]) -> dict:
    """Per-column uniqueness, then minimal unique non-measure combos (<=3 columns),
    first on all rows, then (if none) on exact-deduplicated rows."""
    single = []
    for c in cols:
        qc = q(c)
        distinct, nulls = con.execute(
            f"SELECT count(DISTINCT {qc}), count(*) FILTER (WHERE {qc} IS NULL) FROM t"
        ).fetchone()
        dup_rows = con.execute(
            f"SELECT coalesce(sum(cnt), 0), count(*) FROM (SELECT {qc}, count(*) cnt "
            f"FROM t WHERE {qc} IS NOT NULL GROUP BY 1 HAVING count(*) > 1)"
        ).fetchone()
        examples = con.execute(
            f"SELECT {qc}, count(*) FROM t WHERE {qc} IS NOT NULL GROUP BY 1 "
            f"HAVING count(*) > 1 ORDER BY 2 DESC, 1 LIMIT 3"
        ).fetchall()
        single.append(dict(col=c, distinct=distinct, nulls=nulls,
                           dup_rows=dup_rows[0], dup_values=dup_rows[1],
                           examples=examples,
                           unique=(distinct == n and nulls == 0)))

    key_cols = [c for c in cols if c not in measure_cols]
    combos = _minimal_combos(con, key_cols, "t", n)
    on_distinct = False
    if not combos:
        con.execute("CREATE OR REPLACE TEMP TABLE t_distinct AS SELECT DISTINCT * FROM t")
        nd = con.execute("SELECT count(*) FROM t_distinct").fetchone()[0]
        if nd < n:
            combos = _minimal_combos(con, key_cols, "t_distinct", nd)
            on_distinct = bool(combos)
    likely = _pick_likely(combos)
    return {"single": single, "combos": combos, "on_distinct": on_distinct,
            "likely": likely, "excluded": sorted(measure_cols, key=cols.index)}


def _id_like(c: str) -> bool:
    lc = c.lower()
    return lc == "id" or lc.endswith("_id") or lc.endswith("-id") or lc == "sku"


def _pick_likely(combos: list[tuple]) -> tuple | None:
    """Prefer the combo with the most id-like column names, then fewest columns."""
    if not combos:
        return None
    return sorted(combos, key=lambda c: (-sum(_id_like(x) for x in c), len(c)))[0]


def fmt_combo(combo) -> str:
    return "(" + ", ".join(f"`{c}`" for c in combo) + ")" if len(combo) > 1 else f"`{combo[0]}`"


def render(profiles: list[dict]) -> str:
    out = []
    w = out.append
    w("# Data profile")
    w("")
    w(f"Generated by `scripts/profile_data.py` on "
      f"{datetime.now():%Y-%m-%d %H:%M} using DuckDB {duckdb.__version__}.")
    w("")
    w("Every column was read as raw text (`all_varchar`), so formats below are exactly "
      "as they appear in the files. This report describes the files only; it does not "
      "fix anything or interpret business meaning.")
    w("")
    w("**Column kind** is inferred mechanically: *date/time* if ≥50% of non-blank values "
      "have a date-like character shape; *epoch-int* if the column name suggests a time "
      "and every value is a 10-digit integer; *numeric* if ≥50% of non-blank values cast "
      "to a number; otherwise *text*. **Shape** masks digits as `9` and letters as `A` "
      "(literal `T`/`Z` kept).")
    w("")
    w("## Summary")
    w("")
    w("**Likely primary key** = the smallest set of non-measure columns (≤3) that is "
      "unique and non-null across all rows, preferring id-like column names. Measure "
      "columns (numeric with decimals, or numeric with names like amount/fee/rate/hours/"
      "quantity) are excluded so a coincidentally unique amount is not offered as a key. "
      "If nothing is unique on all rows, the search is repeated after removing exact "
      "duplicate rows, and that is stated.")
    w("")
    w("| File | Rows | Columns | Likely primary key | Unique on all rows? | Exact duplicate rows | Parse rejects |")
    w("|---|---:|---:|---|---|---:|---:|")
    for p in profiles:
        k = p["keys"]
        likely = fmt_combo(k["likely"]) if k["likely"] else "none found (≤3 cols)"
        uniq = ("no — only after removing exact duplicate rows" if k["on_distinct"]
                else "yes" if k["likely"] else "no")
        w(f"| `{p['path']}` | {p['n']:,} | {len(p['cols'])} | {likely} | {uniq} | "
          f"{p['full_dupes']} | {len(p['rejects'])} |")
    w("")

    w("## Flags")
    w("")
    w("Mechanically detected items worth a look. Listed, not interpreted.")
    w("")
    any_flag = False
    for p in profiles:
        flags = []
        k = p["keys"]
        if not k["likely"]:
            flags.append("No unique key of ≤3 non-measure columns, even after removing "
                         "exact duplicate rows.")
        elif k["on_distinct"]:
            flags.append(f"{fmt_combo(k['likely'])} is unique only after removing exact "
                         f"duplicate rows.")
        if k["likely"] and k["on_distinct"]:
            for s in k["single"]:
                if s["col"] in k["likely"] and s["dup_rows"]:
                    ex = ", ".join(f"`{v}`×{c}" for v, c in s["examples"])
                    flags.append(f"`{s['col']}` repeats on all rows: {s['dup_values']} "
                                 f"value(s) across {s['dup_rows']} rows (e.g. {ex}).")
        if p["full_dupes"]:
            flags.append(f"{p['full_dupes']} row(s) are exact duplicates of another row.")
        if p["rejects"]:
            flags.append(f"{len(p['rejects'])} line(s) rejected by the CSV reader.")
        for cs in p["col_stats"]:
            if cs["kind"] == "date/time" and len(cs["date_info"]["formats"]) + (
                    1 if cs["date_info"]["unparsed"] else 0) > 1:
                fm = ", ".join(f"`{k}`×{v}" for k, v in cs["date_info"]["formats"].items())
                extra = (f"; {cs['date_info']['unparsed']} unparsed"
                         if cs["date_info"]["unparsed"] else "")
                flags.append(f"`{cs['name']}` mixes date formats: {fm}{extra}.")
            elif cs["kind"] == "date/time" and cs["date_info"]["unparsed"]:
                flags.append(f"`{cs['name']}`: {cs['date_info']['unparsed']} value(s) "
                             f"did not parse with any tried format.")
            if cs["kind"] == "numeric" and cs["num_bad"]:
                ex = ", ".join(f"`{v}`" for v in cs["bad_num_examples"])
                flags.append(f"`{cs['name']}` is mostly numeric but {cs['num_bad']} "
                             f"value(s) are not: {ex}.")
            if cs["nulls"] or cs["ws_only"]:
                flags.append(f"`{cs['name']}` has {cs['nulls']} null and "
                             f"{cs['ws_only']} whitespace-only value(s).")
            if cs["padded"]:
                flags.append(f"`{cs['name']}` has {cs['padded']} value(s) with "
                             f"leading/trailing whitespace.")
            if cs["placeholder"]:
                flags.append(f"`{cs['name']}` has {cs['placeholder']} placeholder-like "
                             f"value(s) ({'/'.join(PLACEHOLDERS)}).")
            if cs["distinct_values"]:
                lowered = {}
                for v, _ in cs["distinct_values"]:
                    if v is None:
                        continue
                    lowered.setdefault(v.strip().lower(), []).append(v)
                variants = [vs for vs in lowered.values() if len(vs) > 1]
                for vs in variants:
                    flags.append(f"`{cs['name']}` has case/whitespace variants of one "
                                 f"value: {', '.join(repr(v) for v in vs)}.")
        if flags:
            any_flag = True
            w(f"### `{p['path']}`")
            w("")
            for f in flags:
                w(f"- {f}")
            w("")
    if not any_flag:
        w("None.")
        w("")

    for p in profiles:
        fi = p["file_info"]
        w(f"## `{p['path']}`")
        w("")
        w(f"- Rows (excluding header): **{p['n']:,}**; physical lines in file: "
          f"{fi['physical_lines']:,}; size: {fi['bytes']:,} bytes; line endings: "
          f"{fi['line_endings']}; UTF-8 BOM: {'yes' if fi['utf8_bom'] else 'no'}")
        w(f"- Header: `{fi['header']}`")
        w(f"- Exact duplicate rows: {p['full_dupes']}")
        if p["rejects"]:
            w(f"- CSV reader rejected {len(p['rejects'])} line(s):")
            for line, etype, csv_line in p["rejects"][:10]:
                w(f"  - line {line} ({etype}): `{md_escape(csv_line)}`")
        w("")

        w("### Primary key")
        w("")
        k = p["keys"]
        if k["likely"]:
            w(f"Likely primary key: {fmt_combo(k['likely'])} — "
              + ("unique and non-null only **after removing exact duplicate rows**."
                 if k["on_distinct"] else "unique and non-null on all rows."))
        else:
            w("Likely primary key: none found among ≤3 non-measure columns.")
        if k["excluded"]:
            w(f"Excluded from key search as measures: "
              + ", ".join(f"`{c}`" for c in k["excluded"]) + ".")
        w("")
        w("Per-column uniqueness:")
        w("")
        w("| Column | Distinct | Nulls | Unique & non-null | Repeated values (rows) | Top repeats |")
        w("|---|---:|---:|---|---|---|")
        for s in p["keys"]["single"]:
            ex = ", ".join(f"`{md_escape(v)}`×{c}" for v, c in s["examples"])
            w(f"| `{s['col']}` | {s['distinct']:,} | {s['nulls']} | "
              f"{'yes' if s['unique'] else 'no'} | "
              f"{s['dup_values']:,} ({s['dup_rows']:,}) | {ex} |")
        w("")
        if len(k["combos"]) > 1:
            w("All minimal unique non-measure column sets found (some may be "
              "coincidental in this extract):")
            w("")
            for combo in k["combos"][:10]:
                w(f"- {fmt_combo(combo)}")
            if len(k["combos"]) > 10:
                w(f"- …and {len(k['combos']) - 10} more")
            w("")

        w("### Columns")
        w("")
        w("| Column | Kind | Nulls | Whitespace-only | Padded | Distinct | Min | Max | Notes |")
        w("|---|---|---:|---:|---:|---:|---|---|---|")
        for cs in p["col_stats"]:
            lo = hi = ""
            notes = []
            if cs["kind"] in ("date/time", "epoch-int"):
                lo = cs["date_info"].get("min", "")
                hi = cs["date_info"].get("max", "")
                if cs["date_info"]["unparsed"]:
                    notes.append(f"{cs['date_info']['unparsed']} unparsed: " + ", ".join(
                        f"`{v}`" for v in cs["date_info"].get("unparsed_examples", [])))
            elif cs["kind"] == "numeric":
                lo, hi = _fmt_num(cs["num_min"]), _fmt_num(cs["num_max"])
                notes.append("decimal places seen: " + ",".join(map(str, cs["dec_places"])))
                if cs["num_bad"]:
                    notes.append(f"{cs['num_bad']} non-numeric: " + ", ".join(
                        f"`{md_escape(v)}`" for v in cs["bad_num_examples"]))
            if cs["placeholder"]:
                notes.append(f"{cs['placeholder']} placeholder-like")
            w(f"| `{cs['name']}` | {cs['kind']} | {cs['nulls']} | {cs['ws_only']} | "
              f"{cs['padded']} | {cs['distinct']:,} | {md_escape(lo)} | {md_escape(hi)} | "
              f"{'; '.join(notes)} |")
        w("")

        dt_cols = [cs for cs in p["col_stats"] if cs["kind"] in ("date/time", "epoch-int")]
        if dt_cols:
            w("### Date/time formats")
            w("")
            w("| Column | Shape | Count | Raw examples |")
            w("|---|---|---:|---|")
            for cs in dt_cols:
                for s, (cnt, ex) in sorted(cs["shapes"].items(), key=lambda kv: -kv[1][0]):
                    w(f"| `{cs['name']}` | `{md_escape(s)}` | {cnt:,} | "
                      + ", ".join(f"`{md_escape(e)}`" for e in ex) + " |")
            w("")

        cat_cols = [cs for cs in p["col_stats"] if cs["distinct_values"]]
        if cat_cols:
            w("### Low-cardinality text values (≤15 distinct)")
            w("")
            for cs in cat_cols:
                vals = ", ".join(f"`{md_escape(v) if v is not None else 'NULL'}` ({c:,})"
                                 for v, c in cs["distinct_values"])
                w(f"- `{cs['name']}`: {vals}")
            w("")
    return "\n".join(out) + "\n"


def _fmt_num(x) -> str:
    if x is None:
        return ""
    return f"{x:,.4f}".rstrip("0").rstrip(".") if x != int(x) else f"{int(x):,}"


def main() -> None:
    con = duckdb.connect()  # in-memory; nothing is written to the warehouse
    files = sorted(p for d in DATA_DIRS for p in d.glob("*.csv"))
    profiles = [profile_file(con, f) for f in files]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(profiles), encoding="utf-8")
    print(f"Profiled {len(profiles)} files -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
