from pathlib import Path

import pandas as pd


BASE = Path(__file__).resolve().parent
LAUNCH = pd.Timestamp("2026-09-28", tz="Asia/Kolkata")

city_map = {
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "bengaluru": "Bengaluru",
    "bombay": "Mumbai",
    "mumbai": "Mumbai",
    "gurgaon": "Gurugram",
    "gurugram": "Gurugram",
    "hyd": "Hyderabad",
    "hyderabad": "Hyderabad",
}


def normalize_city(value):
    return city_map.get(str(value).strip().lower(), str(value).strip())


orders = pd.read_csv(BASE / "orders.csv")
raw_row_count = len(orders)
raw_orders = orders.copy()

# Prefer app rows for cross-system duplicates, then remove all duplicate order IDs.
orders["_source_rank"] = orders["source_system"].map({"app": 0, "legacy_pos": 1}).fillna(2)
orders = orders.sort_values("_source_rank").drop_duplicates("order_id", keep="first").drop(
    columns="_source_rank"
)

utc_mask = orders["source_system"] == "legacy_pos"
utc_times = (
    pd.to_datetime(orders.loc[utc_mask, "created_at"], utc=True)
    .dt.tz_convert("Asia/Kolkata")
)
app_times = (
    pd.to_datetime(
        orders.loc[~utc_mask, "created_at"],
        format="%Y-%m-%d %H:%M:%S",
    ).dt.tz_localize("Asia/Kolkata")
)
orders["created_at_ist"] = pd.concat([utc_times, app_times]).sort_index()
orders["city"] = orders["city"].map(normalize_city)
orders["is_night"] = orders["created_at_ist"].dt.hour < 4

clean_delivered = orders[
    (orders["status"] == "DELIVERED") & (orders["is_test"] == False)
].copy()
clean_delivered["is_since_launch"] = clean_delivered["created_at_ist"] >= LAUNCH

since_launch = clean_delivered[clean_delivered["is_since_launch"]].copy()

# Refunds are linked to the original order ID and inherit the original order's launch,
# city and night/day classification.
refunds = orders[orders["status"] == "REFUNDED"].copy()
refunds["base_order_id"] = refunds["order_id"].str.replace(r"-R$", "", regex=True)
original = clean_delivered[
    ["order_id", "city", "is_night", "created_at_ist", "gmv"]
].rename(columns={"gmv": "delivered_gmv"})
refunds = refunds.merge(original, left_on="base_order_id", right_on="order_id", how="left")
refunds = refunds[
    (refunds["created_at_ist_y"] >= LAUNCH)
].copy()
refunds = refunds.rename(
    columns={
        "city_x": "refund_city_raw",
        "city_y": "city",
        "is_night_y": "is_night",
    }
)

# 1. Delivered orders after cleaning.
delivered_count = len(clean_delivered)

# 2. Net GMV by city since launch.
net_gmv_delivered = (
    since_launch.groupby("city")["gmv"].sum()
)
net_gmv_refunds = refunds.groupby("city")["gmv"].sum()
net_gmv = (net_gmv_delivered.add(net_gmv_refunds, fill_value=0)).sort_values(ascending=False)

# 3. Share of delivered orders that are night orders since launch.
night_count_since_launch = int(since_launch["is_night"].sum())
night_share = night_count_since_launch / len(since_launch) * 100

# 4. Average order value.
aov = since_launch.groupby("is_night")["gmv"].mean()

# 5. On-time percentage.
since_launch["on_time"] = (
    since_launch["delivered_minutes"] <= since_launch["promised_minutes"]
)
on_time = since_launch.groupby("is_night")["on_time"].mean() * 100

# 6. Contribution margin per order.
rider_cost = pd.read_csv(BASE / "cost_rider_by_hour.csv")
with open(BASE / "cost_sheet.json", "r", encoding="utf-8") as handle:
    import json
    costs = json.load(handle)

since_launch["rider_hour"] = since_launch["created_at_ist"].dt.hour
since_launch = since_launch.merge(
    rider_cost, left_on="rider_hour", right_on="hour", how="left"
)
since_launch["net_revenue"] = (
    costs["gross_margin_on_goods"] * (since_launch["gmv"] - since_launch["discount"])
    + since_launch["delivery_fee"]
)
since_launch["packaging_cost"] = costs["packaging_cost_per_order"]

stores = pd.read_csv(BASE / "stores.csv")
night_stores = stores[stores["night_enabled"] == True].copy()

night_end = since_launch["created_at_ist"].max().normalize()
night_dates = pd.date_range(LAUNCH.normalize(), night_end, freq="D", tz="Asia/Kolkata")
night_store_nights = len(night_stores) * len(night_dates)
night_store_cost = night_store_nights * costs["night_store_cost_per_store_per_night_inr"]
night_store_cost_per_order = (
    night_store_cost / night_count_since_launch if night_count_since_launch else 0
)

night_orders = since_launch[since_launch["is_night"]].copy()
day_orders = since_launch[~since_launch["is_night"]].copy()

def cm_per_order(frame):
    revenue = frame["net_revenue"].sum()
    rider = frame["rider_cost_per_order"].sum()
    packaging = frame["packaging_cost"].sum()
    return (revenue - rider - packaging) / len(frame) if len(frame) else 0

night_cm = cm_per_order(night_orders) - night_store_cost_per_order
day_cm = cm_per_order(day_orders)

# 7. City with the most negative night contribution margin per night order.
city_night_cm = {}
night_enabled_by_city = night_stores.groupby("city").size()
for city, frame in night_orders.groupby("city"):
    city_store_nights = night_enabled_by_city.get(city, 0) * len(night_dates)
    city_store_cost = (
        city_store_nights * costs["night_store_cost_per_store_per_night_inr"]
    )
    city_night_cm[city] = cm_per_order(frame) - city_store_cost / len(frame)
negative_city = min(city_night_cm, key=city_night_cm.get)

# 8. Night repeat rate.
night_customers = since_launch[since_launch["is_night"]]
customer_night_counts = night_customers.groupby("customer_id").size()
repeat_rate = (
    customer_night_counts.gt(1).sum() / len(customer_night_counts) * 100
    if len(customer_night_counts)
    else 0
)

# 9. Refund rate by night/day. Refunds are mapped to the original order.
refund_gmv = refunds.groupby("is_night")["gmv"].apply(lambda s: s.abs().sum())
gmv = since_launch.groupby("is_night")["gmv"].sum()
refund_rate = refund_gmv.div(gmv).mul(100).fillna(0)

# 10. Duplicate order rows removed.
deduplicated_count = len(orders)
duplicate_count = raw_row_count - deduplicated_count

# 11. Raw rows stamped in UTC.
utc_count = int(raw_orders["created_at"].str.endswith("Z").sum())

# 12. Experiment lift.
assignment = pd.read_csv(BASE / "experiment_assignment.csv")
night_experiment = since_launch[since_launch["is_night"]][
    ["customer_id", "order_id"]
].merge(assignment, on="customer_id", how="inner")
night_orders_by_group = night_experiment.groupby("experiment_group").size()
assigned_users = assignment.groupby("experiment_group").size()
orders_per_user = night_orders_by_group.div(assigned_users)
lift = (
    orders_per_user["free_delivery"] / orders_per_user["control"] - 1
) * 100

print(f"Delivered count: {delivered_count}")
print("Net GMV:")
print(net_gmv.to_string())
print(f"Night share: {night_share:.4f}%")
print("AOV:")
print(aov.to_string())
print("On-time:")
print(on_time.to_string())
print(f"Night CM: {night_cm:.4f}")
print(f"Day CM: {day_cm:.4f}")
print(f"Negative city: {negative_city} ({city_night_cm[negative_city]:.4f})")
print(f"Night repeat rate: {repeat_rate:.4f}%")
print("Refund rate:")
print(refund_rate.to_string())
print(f"Duplicates removed: {duplicate_count}")
print(f"UTC raw rows: {utc_count}")
print("Experiment orders per assigned user:")
print(orders_per_user.to_string())
print(f"Lift: {lift:.4f}%")
