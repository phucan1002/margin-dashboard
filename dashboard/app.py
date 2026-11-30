"""Southbank Homewares - margin by fulfilment location.

Answers: what is the margin by fulfilment location after COGS, channel fees and labour?

Run from the repo root (venv active):
    streamlit run dashboard/app.py

Data rules:
- Reads only the dbt marts (tables): from data/warehouse.duckdb (read-only) by default,
  or from Azure SQL with WAREHOUSE=azure (see dashboard/azure_warehouse.py: the session
  runs as the low-privilege dashboard_app user with read-only session context, and
  row-level security in the database filters rows by role and location).
- All warehouse access goes through run_query(); every value is a query parameter.
- Rows are filtered to the user's allowed locations IN SQL, before anything is shown.
- Every P&L figure comes from rpt_pnl_lines, which is tested against the Xero P&L.
"""

from __future__ import annotations

import html
import json
import os
from decimal import Decimal
from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
# Backend: WAREHOUSE=duckdb (default, local file) or WAREHOUSE=azure (Azure SQL).
WAREHOUSE = os.environ.get("WAREHOUSE", "duckdb").strip().lower()
DUCKDB_PATH = Path(os.environ.get("SOUTHBANK_WAREHOUSE", ROOT / "data" / "warehouse.duckdb"))
ACCESS_FILE = ROOT / "config" / "access.json"
RUN_RESULTS = ROOT / "target" / "run_results.json"

# Colour follows the location, never its rank, so a filtered view keeps each
# location's colour. Reference palette slots 1-3 (validated all-pairs for CVD).
LOCATION_COLOURS = {"Melbourne": "#2a78d6", "Brisbane": "#eb6834", "Amazon FBA": "#1baf7a"}
LOCATION_ORDER = list(LOCATION_COLOURS)
# Queries filter with a fixed "location IN (?, ?, ?)"; unused slots are passed as NULL,
# which never matches. Keeps the SQL text constant - values only ever go in as parameters.
LOCATION_SLOTS = 3
ZERO_LINE_COLOUR = "#8a8984"
SINGLE_SERIES_COLOUR = "#2a78d6"


# --------------------------------------------------------------------------- data access


@st.cache_data(ttl=600, show_spinner=False)
def run_query(sql: str, params: tuple = (), *, access: tuple[str, tuple[str, ...]]) -> pd.DataFrame:
    """The ONLY function that touches the warehouse.

    Callers pass SQL text, a tuple of parameter values ('?' placeholders, same SQL on both
    backends) and access = (role, allowed locations). A short-lived connection is opened
    per query: on DuckDB read-only, so the dashboard never holds a lock that would stop
    `dbt build`; on Azure SQL as dashboard_app with read-only session context set from
    `access`, so row-level security filters rows in the database as well.
    The cache key includes params AND access, so one user's results never serve another,
    even for queries whose rows are filtered only by session context.
    """
    role, locations = access
    if WAREHOUSE == "azure":
        import azure_warehouse  # dashboard/azure_warehouse.py; only needed for Azure

        con = azure_warehouse.connect_reader(role, list(locations))
        try:
            columns, rows = azure_warehouse.query(con, sql, params)
        finally:
            con.close()
        df = pd.DataFrame.from_records(rows, columns=columns)
    else:
        con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
        try:
            df = con.execute(sql, list(params)).df()
        finally:
            con.close()
    # DECIMAL columns may arrive as Python Decimal objects; charts need floats.
    for col in df.columns:
        if df[col].dtype == object and df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = df[col].map(lambda v: float(v) if isinstance(v, Decimal) else v)
    return df


def location_params(allowed: list[str]) -> tuple:
    if len(allowed) > LOCATION_SLOTS:
        raise ValueError(f"At most {LOCATION_SLOTS} locations are supported, got {allowed}")
    return tuple(allowed) + (None,) * (LOCATION_SLOTS - len(allowed))


def enforce_locations(df: pd.DataFrame, allowed: list[str]) -> pd.DataFrame:
    """Second line of defence: refuse to render if any row is outside the user's locations."""
    if "location" in df.columns:
        leaked = set(df["location"].dropna()) - set(allowed)
        if leaked:
            st.error("Access check failed: data for another location was returned. Nothing is shown.")
            st.stop()
    return df


# --------------------------------------------------------------------------- formatting


def fmt_money(value: float | None, decimals: int = 0) -> str:
    """-$1,234 (sign before the dollar sign), never $-1,234."""
    if value is None or pd.isna(value):
        return "–"
    rounded = round(float(value), decimals)
    sign = "-" if rounded < 0 else ""
    return f"{sign}${abs(rounded):,.{decimals}f}"


def fmt_pct(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "–"
    return f"{value:.1%}"


def month_label(month_key: str) -> str:
    return pd.Timestamp(f"{month_key}-01").strftime("%b %Y")


def month_short(month_key: str) -> str:
    """'Jan' - chart axis label; the year is in the chart subtitle (all data is 2026)."""
    return pd.Timestamp(f"{month_key}-01").strftime("%b")


# d3 format: "$,.0f" renders -1234 as "−$1,234" (sign before the currency symbol).
AXIS_MONEY = "$,.0f"


# --------------------------------------------------------------------------- measures


def measures(lines: pd.DataFrame) -> dict:
    """Margin measures from rpt_pnl_lines rows (account_class, amount). Costs are positive."""
    by_class = lines.groupby("account_class")["amount"].sum()
    revenue = float(by_class.get("Revenue", 0.0))
    cogs = float(by_class.get("COGS", 0.0))
    fees = float(by_class.get("Channel fees", 0.0))
    labour = float(by_class.get("Labour", 0.0))
    gross_margin = revenue - cogs
    contribution = gross_margin - fees - labour

    def share(x: float) -> float | None:
        return x / revenue if revenue else None

    return {
        "revenue": revenue,
        "cogs": cogs,
        "fees": fees,
        "labour": labour,
        "gross_margin": gross_margin,
        "gross_margin_pct": share(gross_margin),
        "contribution": contribution,
        "contribution_pct": share(contribution),
        "labour_pct": share(labour),
    }


# --------------------------------------------------------------------------- charts


def location_colour_scale(allowed: list[str]) -> alt.Scale:
    # Domain = only the user's locations, so the legend never names a hidden location.
    domain = [loc for loc in LOCATION_ORDER if loc in allowed]
    return alt.Scale(domain=domain, range=[LOCATION_COLOURS[loc] for loc in domain])


def location_legend(allowed: list[str]) -> alt.Legend | None:
    # One series: no legend box, the chart title names it. Otherwise a legend below the
    # plot that wraps to a second row (max 2 columns) so it fits a phone-width chart.
    if len(allowed) <= 1:
        return None
    return alt.Legend(title=None, orient="bottom", direction="horizontal", columns=2)


def chart_title(text: str, subtitle: str) -> alt.TitleParams:
    # Short title (fits ~320px) + subtitle for the detail, instead of one long line that
    # Vega would clip at narrow widths.
    return alt.TitleParams(text=text, subtitle=subtitle, anchor="start", subtitleColor="#52514e")


def revenue_by_month_chart(df: pd.DataFrame, allowed: list[str], title: alt.TitleParams) -> alt.Chart:
    month_order = list(dict.fromkeys(df.sort_values("month")["month_label"]))
    return (
        alt.Chart(df, title=title)
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("month_label:N", sort=month_order, title=None, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("location:N", sort=LOCATION_ORDER),
            y=alt.Y("revenue:Q", title="Revenue ex GST", axis=alt.Axis(format=AXIS_MONEY)),
            color=alt.Color(
                "location:N",
                scale=location_colour_scale(allowed),
                legend=location_legend(allowed),
            ),
            tooltip=[
                alt.Tooltip("month_label:N", title="Month"),
                alt.Tooltip("location:N", title="Location"),
                alt.Tooltip("revenue:Q", title="Revenue ex GST", format=AXIS_MONEY),
            ],
        )
        .properties(height=320)
    )


def margin_trend_chart(df: pd.DataFrame, allowed: list[str], title: alt.TitleParams) -> alt.LayerChart:
    month_order = list(dict.fromkeys(df.sort_values("month")["month_label"]))
    x = alt.X("month_label:N", sort=month_order, title=None, axis=alt.Axis(labelAngle=0))
    y = alt.Y("contribution_pct:Q", title="Contribution margin %",
              axis=alt.Axis(format=".0%"))
    # Lines are labelled directly at their last point, so no legend is needed.
    colour = alt.Color("location:N", scale=location_colour_scale(allowed), legend=None)
    hover = alt.selection_point(fields=["month_label"], nearest=True, on="pointerover",
                                empty=False, clear="pointerout")
    tooltip = [
        alt.Tooltip("month_label:N", title="Month"),
        alt.Tooltip("location:N", title="Location"),
        alt.Tooltip("contribution_pct:Q", title="Contribution margin %", format=".1%"),
        alt.Tooltip("contribution:Q", title="Contribution margin", format=AXIS_MONEY),
    ]

    base = alt.Chart(df).encode(x=x)
    lines = base.mark_line(strokeWidth=2).encode(y=y, color=colour)
    points = base.mark_point(filled=True, size=64).encode(
        y=y, color=colour, tooltip=tooltip
    ).add_params(hover)
    crosshair = base.mark_rule(color=ZERO_LINE_COLOUR, strokeWidth=1).encode(
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0))
    )
    zero = alt.Chart(pd.DataFrame({"zero": [0]})).mark_rule(
        color=ZERO_LINE_COLOUR, strokeDash=[4, 3]
    ).encode(y="zero:Q")
    layers = [zero, crosshair, lines, points]
    if 1 < len(allowed) <= 4:
        # Direct labels (identity never by colour alone), right-aligned at the last point
        # so they stay inside the plot at phone width. Above the point when the value is
        # >= 0, below it when negative - so a line ending just under 0% is not labelled
        # on top of the dashed 0% line.
        last = df[df["month"] == df["month"].max()]
        for subset, baseline, dy in [
            (last[last["contribution_pct"] >= 0], "bottom", -8),
            (last[last["contribution_pct"] < 0], "top", 8),
        ]:
            if not subset.empty:
                layers.append(alt.Chart(subset).mark_text(
                    align="right", baseline=baseline, dx=-4, dy=dy,
                    color="#52514e", fontWeight="bold",
                ).encode(x=x, y=y, text="location:N"))
    return alt.layer(*layers, title=title).properties(height=320)


def gross_profit_by_product_chart(df: pd.DataFrame, title: alt.TitleParams) -> alt.Chart:
    order = df.sort_values("gross_profit", ascending=False)["product_name"].tolist()
    return (
        alt.Chart(df, title=title)
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, color=SINGLE_SERIES_COLOUR)
        .encode(
            x=alt.X("gross_profit:Q", title="Gross profit ex GST",
                    axis=alt.Axis(format=AXIS_MONEY, tickCount=4)),
            # labelLimit caps the product-name column so bars keep room on a phone;
            # a cut name is ended with "…" and the full name is in the tooltip and table.
            y=alt.Y("product_name:N", sort=order, title=None, axis=alt.Axis(labelLimit=150)),
            tooltip=[
                alt.Tooltip("product_name:N", title="Product"),
                alt.Tooltip("category:N", title="Category"),
                alt.Tooltip("revenue:Q", title="Revenue ex GST", format=AXIS_MONEY),
                alt.Tooltip("cogs:Q", title="COGS", format=AXIS_MONEY),
                alt.Tooltip("gross_profit:Q", title="Gross profit", format=AXIS_MONEY),
                alt.Tooltip("gross_profit_pct:Q", title="Gross profit %", format=".1%"),
            ],
        )
    )


def product_chart_height(n_products: int) -> int:
    # 24px per product so every name has room (Vega drops labels that would overlap).
    return max(240, 24 * n_products + 80)


# --------------------------------------------------------------------------- tabs


# px. The KPI row wraps: 4 across at 1400px, 2x2 at ~900px with the sidebar open
# (~440px content), 1 per row on a phone. Wide enough for "-$217,929" without clipping.
KPI_CARD_WIDTH = 200


def kpi_card(container, label: str, value: str, delta: str | None, help_text: str,
             inverse: bool = False, compared_to: str | None = None) -> None:
    # No delta (and so no arrow) unless there is a real change versus the previous month.
    container.metric(
        label,
        value,
        delta=delta,
        delta_color="inverse" if inverse else "normal",
        delta_description=compared_to if delta else None,
        help=help_text,
        border=True,
        width=KPI_CARD_WIDTH,
    )


def money_delta(current: float, previous: float) -> str | None:
    diff = round(current - previous)
    return fmt_money(diff) if diff != 0 else None


def pct_delta(current: float | None, previous: float | None) -> str | None:
    if current is None or previous is None:
        return None
    diff = round((current - previous) * 100, 1)
    return f"{diff:+.1f} pp" if diff != 0 else None


def overview_tab(pnl: pd.DataFrame, allowed: list[str], period: str, months: list[str],
                 role: str) -> None:
    current = pnl if period == "ALL" else pnl[pnl["month"] == period]
    previous = None
    if period != "ALL" and months.index(period) > 0:
        previous = pnl[pnl["month"] == months[months.index(period) - 1]]
    period_text = "Jan–Jun 2026" if period == "ALL" else month_label(period)

    cur = measures(current)
    prev = measures(previous) if previous is not None else None
    compared_to = f"vs {month_label(months[months.index(period) - 1])}" if prev else None

    st.subheader(f"Margin after COGS, channel fees and labour · {period_text}")
    # Horizontal container that wraps: cards keep a fixed width so values are never cut.
    kpis = st.container(horizontal=True, wrap=True, gap="small")
    kpi_card(kpis, "Revenue", fmt_money(cur["revenue"]),
             money_delta(cur["revenue"], prev["revenue"]) if prev else None,
             "Revenue ex GST: sales net of discounts and refunds (Xero accounts 200, 201).",
             compared_to=compared_to)
    kpi_card(kpis, "Gross margin", fmt_pct(cur["gross_margin_pct"]),
             pct_delta(cur["gross_margin_pct"], prev["gross_margin_pct"]) if prev else None,
             "Gross margin %: (revenue − COGS) ÷ revenue.", compared_to=compared_to)
    kpi_card(kpis, "Contribution margin", fmt_money(cur["contribution"]),
             money_delta(cur["contribution"], prev["contribution"]) if prev else None,
             "Revenue − COGS − channel fees − fulfilment labour (wages + super).",
             compared_to=compared_to)
    labour_help = "Warehouse wages + super ÷ revenue."
    if "Amazon FBA" in allowed:  # don't name a location the user cannot see
        labour_help += " Amazon FBA has no warehouse labour."
    kpi_card(kpis, "Labour / revenue", fmt_pct(cur["labour_pct"]),
             pct_delta(cur["labour_pct"], prev["labour_pct"]) if prev else None,
             labour_help, inverse=True, compared_to=compared_to)

    # Trend charts always show all six months.
    revenue = (
        pnl[pnl["account_class"] == "Revenue"]
        .groupby(["month", "location"], as_index=False)["amount"].sum()
        .rename(columns={"amount": "revenue"})
    )
    revenue["month_label"] = revenue["month"].map(month_short)

    trend_rows = []
    for (month, location), group in pnl.groupby(["month", "location"]):
        m = measures(group)
        trend_rows.append({"month": month, "location": location,
                           "contribution": m["contribution"],
                           "contribution_pct": m["contribution_pct"]})
    trend = pd.DataFrame(trend_rows)
    trend["month_label"] = trend["month"].map(month_short)

    # Each chart full width. A single-location chart has no legend, so its title names
    # the location; with several locations the subtitle says what the colours are.
    if len(allowed) > 1:
        rev_title = chart_title("Revenue ex GST by month", "Per fulfilment location · Jan–Jun 2026")
        cm_title = chart_title("Contribution margin % by month",
                               "% of revenue, per fulfilment location · Jan–Jun 2026")
    else:
        rev_title = chart_title(f"Revenue ex GST by month – {allowed[0]}", "Jan–Jun 2026")
        cm_title = chart_title(f"Contribution margin % – {allowed[0]}",
                               "% of revenue by month · Jan–Jun 2026")
    st.altair_chart(revenue_by_month_chart(revenue, allowed, rev_title), width="stretch")
    st.altair_chart(margin_trend_chart(trend, allowed, cm_title), width="stretch")

    st.subheader(f"P&L by fulfilment location · {period_text}")
    caption = ("Revenue ex GST. Contribution = revenue − COGS − channel fees − labour. "
               "Costs are shown as negative amounts.")
    if role == "finance":  # only finance has the Reconciliation tab
        caption += " Figures reconcile to the client's Xero P&L (see Reconciliation)."
    st.caption(caption)
    render_pnl_table(pnl_table(current, allowed))


# Static HTML table instead of st.dataframe: the dataframe used fixed pixel column widths
# (~432px), which were clipped at ~900px once the page's vertical scrollbar took 10-17px.
# This table sizes itself to the available width (~405px minimum for 5 columns), amounts
# never wrap, and on a phone it scrolls sideways inside its wrapper.
PNL_TABLE_CSS = (
    "<style>"
    ".pnl-wrap{overflow-x:auto;max-width:100%;}"
    ".pnl{border-collapse:collapse;width:100%;font-size:0.8125rem;"
    "font-variant-numeric:tabular-nums;}"
    ".pnl th,.pnl td{padding:0.35rem 0.4rem;border-bottom:1px solid rgba(128,128,128,0.25);}"
    ".pnl th{font-weight:600;text-align:right;vertical-align:bottom;"
    "background:rgba(128,128,128,0.08);}"
    ".pnl td{text-align:right;white-space:nowrap;}"
    ".pnl th:first-child,.pnl td:first-child{text-align:left;white-space:normal;}"
    ".pnl tr.pnl-subtotal td{font-weight:600;}"
    "</style>"
)
PNL_SUBTOTALS = {"Gross margin", "Contribution"}


def render_pnl_table(table: pd.DataFrame) -> None:
    head = "".join(f"<th>{html.escape(str(col))}</th>" for col in table.columns)
    body = ""
    for _, row in table.iterrows():
        cls = ' class="pnl-subtotal"' if row.iloc[0] in PNL_SUBTOTALS else ""
        cells = "".join(f"<td>{html.escape(str(v))}</td>" for v in row)
        body += f"<tr{cls}>{cells}</tr>"
    # One line of HTML: Markdown would treat indented lines as a code block.
    st.markdown(
        f'{PNL_TABLE_CSS}<div class="pnl-wrap"><table class="pnl">'
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>",
        unsafe_allow_html=True,
    )


def pnl_table(lines: pd.DataFrame, allowed: list[str]) -> pd.DataFrame:
    columns = {loc: measures(lines[lines["location"] == loc])
               for loc in LOCATION_ORDER if loc in allowed}
    if len(columns) > 1:
        columns["Total"] = measures(lines)
    # Short labels so the table stays narrow at ~900px; the caption above defines them.
    rows = [
        ("Revenue", "revenue", 1, fmt_money),
        ("COGS", "cogs", -1, fmt_money),
        ("Gross margin", "gross_margin", 1, fmt_money),
        ("Gross margin %", "gross_margin_pct", 1, fmt_pct),
        ("Channel fees", "fees", -1, fmt_money),
        ("Labour", "labour", -1, fmt_money),
        ("Contribution", "contribution", 1, fmt_money),
        ("Contribution %", "contribution_pct", 1, fmt_pct),
    ]
    return pd.DataFrame({
        "P&L line": [label for label, *_ in rows],
        **{name: [fmt(m[key] * sign if m[key] is not None else None) for _, key, sign, fmt in rows]
           for name, m in columns.items()},
    })


def products_tab(role: str, allowed: list[str], period: str) -> None:
    sales = run_query(
        """
        SELECT d.month_key AS month, p.sku, p.product_name, p.category,
               SUM(f.revenue_ex_gst) AS revenue, SUM(f.cogs) AS cogs
        FROM fct_sales f
        INNER JOIN dim_product p ON p.sku = f.sku
        INNER JOIN dim_date d ON d.date_day = f.event_date
        WHERE f.location IN (?, ?, ?)
        GROUP BY d.month_key, p.sku, p.product_name, p.category
        """,
        location_params(allowed),
        access=(role, tuple(allowed)),
    )
    if period != "ALL":
        sales = sales[sales["month"] == period]
    period_text = "Jan–Jun 2026" if period == "ALL" else month_label(period)
    products = sales.groupby(["sku", "product_name", "category"], as_index=False)[
        ["revenue", "cogs"]].sum()
    products["gross_profit"] = products["revenue"] - products["cogs"]
    products["gross_profit_pct"] = products["gross_profit"] / products["revenue"]

    st.subheader(f"Gross profit by product · {period_text}")
    st.caption(f"Locations: {', '.join(allowed)}. Gross profit = revenue ex GST − COGS, after "
               "refunds. Refunded stock is written off, so a refund reduces revenue but not COGS.")
    st.altair_chart(
        gross_profit_by_product_chart(
            products,
            # Locations are in the caption above; the subtitle stays short enough for a phone.
            chart_title("Gross profit by product", f"Revenue ex GST − COGS · {period_text}"),
        ),
        width="stretch",
        # Height passed to Streamlit itself: a height set only inside the chart spec was
        # squeezed, which made Vega hide every other product name.
        height=product_chart_height(len(products)),
    )
    table = products.sort_values("gross_profit", ascending=False)
    st.dataframe(
        pd.DataFrame({
            "SKU": table["sku"],
            "Product": table["product_name"],
            "Category": table["category"],
            "Revenue ex GST": table["revenue"].map(fmt_money),
            "COGS": table["cogs"].map(fmt_money),
            "Gross profit": table["gross_profit"].map(fmt_money),
            "Gross profit %": table["gross_profit_pct"].map(fmt_pct),
        }),
        hide_index=True,
    )


STATUS_LABELS = {"Matched": "✅ Matched", "Explained": "ℹ️ Explained", "INVESTIGATE": "⚠️ INVESTIGATE"}


def reconciliation_tab(role: str, allowed: list[str]) -> None:
    if role != "finance":  # tabs are not created for other roles; belt and braces
        st.stop()
    recon = enforce_locations(run_query(
        """
        SELECT month, location, account_code, account_name, dashboard_amount, xero_amount,
               difference, status, exception_reason
        FROM rpt_reconciliation_xero
        WHERE location IN (?, ?, ?)
        ORDER BY month, location, account_code
        """,
        location_params(allowed),
        access=(role, tuple(allowed)),
    ), allowed)

    st.subheader("Dashboard vs client's Xero P&L (month × location × account)")
    counts = recon["status"].value_counts()
    c1, c2, c3 = st.columns(3)
    c1.metric("Matched", int(counts.get("Matched", 0)), border=True)
    c2.metric("Explained (approved exception)", int(counts.get("Explained", 0)), border=True)
    c3.metric("To investigate", int(counts.get("INVESTIGATE", 0)), border=True)
    if counts.get("INVESTIGATE", 0):
        st.error("⚠️ Some lines do not reconcile to Xero. Figures for those lines must not be released.")
    else:
        st.success("✅ Every line is matched to Xero or explained by an approved exception.")

    def show(df: pd.DataFrame) -> None:
        st.dataframe(pd.DataFrame({
            "Month": df["month"].map(month_label),
            "Location": df["location"],
            "Account": df["account_code"] + " " + df["account_name"].fillna(""),
            "Dashboard": df["dashboard_amount"].map(lambda v: fmt_money(v, 2)),
            "Xero": df["xero_amount"].map(lambda v: fmt_money(v, 2)),
            "Difference": df["difference"].map(lambda v: fmt_money(v, 2)),
            "Status": df["status"].map(STATUS_LABELS),
            "Reason": df["exception_reason"].fillna(""),
        }), hide_index=True)

    st.markdown("**Lines with any difference** (including differences within tolerance)")
    show(recon[recon["difference"] != 0])
    with st.expander(f"All {len(recon)} lines"):
        show(recon)

    payroll = run_query(
        """
        SELECT pay_run_id, employee_id, timesheet_wages, payroll_wages, wage_difference,
               timesheet_super, payroll_super, super_difference, status
        FROM rpt_reconciliation_payroll
        ORDER BY pay_run_id, employee_id
        """,
        access=(role, tuple(allowed)),
    )
    st.subheader("Timesheet labour cost vs payroll (per employee per completed pay run)")
    p_counts = payroll["status"].value_counts()
    c1, c2 = st.columns(2)
    c1.metric("Matched (within 5 cents)", int(p_counts.get("Matched", 0)), border=True)
    c2.metric("To investigate", int(p_counts.get("INVESTIGATE", 0)), border=True)
    st.dataframe(pd.DataFrame({
        "Pay run": payroll["pay_run_id"],
        "Employee": payroll["employee_id"],
        "Timesheet wages": payroll["timesheet_wages"].map(lambda v: fmt_money(v, 2)),
        "Payroll wages": payroll["payroll_wages"].map(lambda v: fmt_money(v, 2)),
        "Wage difference": payroll["wage_difference"].map(lambda v: fmt_money(v, 2)),
        "Timesheet super": payroll["timesheet_super"].map(lambda v: fmt_money(v, 2)),
        "Payroll super": payroll["payroll_super"].map(lambda v: fmt_money(v, 2)),
        "Super difference": payroll["super_difference"].map(lambda v: fmt_money(v, 2)),
        "Status": payroll["status"].map(STATUS_LABELS),
    }), hide_index=True)


def data_quality_tab(role: str) -> None:
    if role != "finance":
        st.stop()
    st.subheader("dbt test results (last run)")
    if not RUN_RESULTS.exists():
        st.warning("No dbt results found. Run `dbt build` from the repo root.")
        return
    results = json.loads(RUN_RESULTS.read_text(encoding="utf-8"))
    command = results.get("args", {}).get("which", "unknown")
    generated = results.get("metadata", {}).get("generated_at", "unknown")
    tests = [r for r in results.get("results", []) if r.get("unique_id", "").startswith("test.")]
    if command not in ("build", "test") or not tests:
        st.warning(f"The last dbt command was `{command}`, not a build or test, so there are no "
                   "test results to show. Run `dbt build` from the repo root.")
        return
    st.caption(f"From `dbt {command}` at {generated} (UTC).")
    statuses = pd.Series([t["status"] for t in tests]).value_counts()
    c1, c2, c3 = st.columns(3)
    c1.metric("Tests passed", int(statuses.get("pass", 0)), border=True)
    c2.metric("Tests failed", int(statuses.get("fail", 0) + statuses.get("error", 0)), border=True)
    c3.metric("Warnings", int(statuses.get("warn", 0)), border=True)
    problems = [t for t in tests if t["status"] != "pass"]
    if problems:
        st.error("⚠️ Some tests did not pass.")
        st.dataframe(pd.DataFrame({
            "Test": [t["unique_id"].split(".")[2] for t in problems],
            "Status": [t["status"] for t in problems],
            "Failing rows": [t.get("failures") for t in problems],
            "Message": [t.get("message") for t in problems],
        }), hide_index=True)
    else:
        st.success(f"✅ All {len(tests)} tests passed.")
    with st.expander(f"All {len(tests)} tests"):
        st.dataframe(pd.DataFrame({
            "Test": [t["unique_id"].split(".")[2] for t in tests],
            "Status": [t["status"] for t in tests],
        }), hide_index=True)


# --------------------------------------------------------------------------- main


def main() -> None:
    st.set_page_config(page_title="Southbank margin", layout="wide")
    users = json.loads(ACCESS_FILE.read_text(encoding="utf-8"))["users"]

    with st.sidebar:
        user = st.selectbox("Demo user", list(users))
        st.caption("Demo access switch, not authentication.")
    role = users[user]["role"]
    allowed = [loc for loc in LOCATION_ORDER if loc in users[user]["locations"]]
    unknown = set(users[user]["locations"]) - set(LOCATION_ORDER)
    if unknown or not allowed:
        st.error(f"Access configuration for '{user}' is invalid: {sorted(unknown) or 'no locations'}.")
        st.stop()

    if WAREHOUSE not in ("duckdb", "azure"):
        st.error(f"Unknown WAREHOUSE '{WAREHOUSE}'. Use 'duckdb' (default) or 'azure'.")
        st.stop()
    if WAREHOUSE == "duckdb" and not DUCKDB_PATH.exists():
        st.error("Warehouse not found. Run `dbt build` from the repo root first.")
        st.stop()

    # Rows are restricted to the user's locations in SQL - before anything is displayed.
    pnl = enforce_locations(run_query(
        """
        SELECT month, location, account_class, SUM(amount) AS amount
        FROM rpt_pnl_lines
        WHERE location IN (?, ?, ?)
        GROUP BY month, location, account_class
        """,
        location_params(allowed),
        access=(role, tuple(allowed)),
    ), allowed)
    months = sorted(pnl["month"].unique())

    with st.sidebar:
        st.markdown(f"**Role:** {role}  \n**Locations:** {', '.join(allowed)}")
        period = st.selectbox(
            "Period", ["ALL"] + months,
            format_func=lambda m: "Jan–Jun 2026 (all months)" if m == "ALL" else month_label(m),
            help="Applies to the KPI cards, the P&L table and Products. Trend charts always show all months.",
        )

    st.title("Southbank Homewares · margin by fulfilment location")

    tab_names = ["Overview", "Products"]
    if role == "finance":
        tab_names += ["Reconciliation", "Data quality"]
    tabs = st.tabs(tab_names)
    with tabs[0]:
        overview_tab(pnl, allowed, period, months, role)
    with tabs[1]:
        products_tab(role, allowed, period)
    if role == "finance":
        with tabs[2]:
            reconciliation_tab(role, allowed)
        with tabs[3]:
            data_quality_tab(role)


main()
