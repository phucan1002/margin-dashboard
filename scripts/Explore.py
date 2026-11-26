import duckdb

def q(title, sql):
    print(f"\n=== {title} ===")
    print(duckdb.sql(sql))

RAW = "data/raw"

# Cau 1: line_id co bi lap khong? Dong lap giong het hay khac nhau?
q("Q1 tong so dong / so line_id khac nhau / so dong khac nhau hoan toan", f"""
    SELECT count(*)                AS tong_dong,
           count(DISTINCT line_id) AS so_line_id,
           (SELECT count(*) FROM (SELECT DISTINCT * FROM '{RAW}/shopify_order_lines.csv')) AS dong_khac_nhau
    FROM '{RAW}/shopify_order_lines.csv'
""")

# Cau 2: chu Z va gio Melbourne
q("Q2 3 don dau tien: gio goc va gio Melbourne", f"""
    SELECT created_at,
           timezone('Australia/Melbourne', created_at::TIMESTAMPTZ) AS gio_melbourne
    FROM read_csv('{RAW}/shopify_order_lines.csv', all_varchar=true)
    ORDER BY created_at LIMIT 3
""")

# Cau 3: gia da gom GST chua? So voi Xero thang 1
q("Q3 Shopify thang 1 (tinh tho) vs Xero account 200", f"""
    SELECT
      (SELECT sum(unit_price * quantity - line_discount)
         FROM '{RAW}/shopify_order_lines.csv'
        WHERE strftime(created_at, '%Y-%m') = '2026-01') AS shopify_tho,
      (SELECT sum(amount)
         FROM 'data/client_records/xero_profit_and_loss.csv'
        WHERE month = '2026-01' AND account_code = 200)   AS xero
""")

# Cau 4: Stripe tinh bang don vi gi?
q("Q4 don SH10001: Shopify vs Stripe", f"""
    SELECT s.order_id, s.unit_price, s.quantity, t.amount AS stripe_amount
    FROM '{RAW}/shopify_order_lines.csv' s
    JOIN '{RAW}/stripe_balance_transactions.csv' t
      ON t.order_id = s.order_id AND t.type = 'charge'
    WHERE s.order_id = 'SH10001'
""")

# Cau 5: dinh dang ngay va dau cua phi Amazon
q("Q5 Amazon: cac loai dong va khoang gia tri", f"""
    SELECT "amount-description", count(*) AS so_dong,
           min(amount) AS nho_nhat, max(amount) AS lon_nhat,
           min("posted-date") AS vi_du_ngay
    FROM read_csv('{RAW}/amazon_settlement.csv', all_varchar=false)
    GROUP BY 1
""")

# Cau 6: status cua timesheet
q("Q6 timesheet theo status", f"""
    SELECT status, count(*) AS so_ca
    FROM '{RAW}/deputy_timesheets.csv'
    GROUP BY status ORDER BY so_ca DESC
""")

# Cau 7: E007 lam o dau theo tung thang
q("Q7 E007: so ca theo thang va chi nhanh", f"""
    SELECT strftime(shift_date, '%Y-%m') AS thang, location, count(*) AS so_ca
    FROM '{RAW}/deputy_timesheets.csv'
    WHERE employee_id = 'E007'
    GROUP BY ALL ORDER BY thang
""")
q("Q7b employees.csv ghi E007 o dau", f"""
    SELECT * FROM '{RAW}/employees.csv' WHERE employee_id = 'E007'
""")

# Cau 8: cac loai earnings_type va rate
q("Q8 payroll cua E001 trong ky dau", f"""
    SELECT earnings_type, hours, rate, amount
    FROM '{RAW}/payroll_lines.csv'
    WHERE employee_id = 'E001' AND pay_run_id = 'PR-20260111'
""")