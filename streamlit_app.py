import json
from pathlib import Path

import pandas as pd
import streamlit as st


BASE = Path(__file__).resolve().parent
LAUNCH = pd.Timestamp("2026-09-28", tz="Asia/Kolkata")

CITY_MAP = {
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


def normalize_city(value: object) -> str:
    city = str(value).strip()
    return CITY_MAP.get(city.lower(), city)


@st.cache_data
def load_data() -> dict[str, object]:
    orders = pd.read_csv(BASE / "orders.csv")
    raw_row_count = len(orders)
    utc_row_count = int(orders["created_at"].str.endswith("Z").sum())

    orders["_source_rank"] = (
        orders["source_system"].map({"app": 0, "legacy_pos": 1}).fillna(2)
    )
    orders = (
        orders.sort_values("_source_rank")
        .drop_duplicates("order_id", keep="first")
        .drop(columns="_source_rank")
        .copy()
    )

    utc_mask = orders["source_system"].eq("legacy_pos")
    utc_times = (
        pd.to_datetime(orders.loc[utc_mask, "created_at"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
    )
    app_times = pd.to_datetime(
        orders.loc[~utc_mask, "created_at"],
        format="%Y-%m-%d %H:%M:%S",
    ).dt.tz_localize("Asia/Kolkata")
    orders["created_at_ist"] = pd.concat([utc_times, app_times]).sort_index()
    orders["city"] = orders["city"].map(normalize_city)
    orders["is_night"] = orders["created_at_ist"].dt.hour < 4

    delivered = orders[
        orders["status"].eq("DELIVERED") & orders["is_test"].eq(False)
    ].copy()
    delivered["is_since_launch"] = delivered["created_at_ist"] >= LAUNCH
    since_launch = delivered[delivered["is_since_launch"]].copy()

    refunds = orders[orders["status"].eq("REFUNDED")].copy()
    refunds["base_order_id"] = refunds["order_id"].str.replace(
        r"-R$", "", regex=True
    )
    originals = delivered[
        ["order_id", "city", "is_night", "created_at_ist"]
    ].rename(
        columns={
            "order_id": "base_order_id",
            "city": "original_city",
            "is_night": "original_is_night",
            "created_at_ist": "original_created_at_ist",
        }
    )
    refunds = refunds.merge(
        originals, on="base_order_id", how="inner", validate="many_to_one"
    )
    refunds = refunds[refunds["original_created_at_ist"] >= LAUNCH].copy()

    stores = pd.read_csv(BASE / "stores.csv")
    stores["city"] = stores["city"].map(normalize_city)
    rider_costs = pd.read_csv(BASE / "cost_rider_by_hour.csv")
    assignment = pd.read_csv(BASE / "experiment_assignment.csv")
    with (BASE / "cost_sheet.json").open(encoding="utf-8") as handle:
        costs = json.load(handle)

    return {
        "orders": orders,
        "delivered": delivered,
        "since_launch": since_launch,
        "refunds": refunds,
        "stores": stores,
        "rider_costs": rider_costs,
        "assignment": assignment,
        "costs": costs,
        "raw_row_count": raw_row_count,
        "utc_row_count": utc_row_count,
    }


def calculate_metrics(data: dict[str, object]) -> dict[str, object]:
    since_launch = data["since_launch"].copy()
    refunds = data["refunds"]
    stores = data["stores"]
    costs = data["costs"]
    rider_costs = data["rider_costs"]
    assignment = data["assignment"]

    since_launch["rider_hour"] = since_launch["created_at_ist"].dt.hour
    since_launch = since_launch.merge(
        rider_costs,
        left_on="rider_hour",
        right_on="hour",
        how="left",
        validate="many_to_one",
    )
    if since_launch["rider_cost_per_order"].isna().any():
        raise ValueError("Rider cost is missing for one or more order hours.")

    since_launch["net_revenue"] = (
        costs["gross_margin_on_goods"]
        * (since_launch["gmv"] - since_launch["discount"])
        + since_launch["delivery_fee"]
    )
    since_launch["packaging_cost"] = costs["packaging_cost_per_order"]
    since_launch["on_time"] = (
        since_launch["delivered_minutes"] <= since_launch["promised_minutes"]
    )

    night_orders = since_launch[since_launch["is_night"]]
    day_orders = since_launch[~since_launch["is_night"]]
    night_count = len(night_orders)

    if since_launch.empty:
        night_dates = pd.DatetimeIndex([], tz="Asia/Kolkata")
    else:
        night_dates = pd.date_range(
            LAUNCH.normalize(),
            since_launch["created_at_ist"].max().normalize(),
            freq="D",
        )

    night_stores = stores[stores["night_enabled"].eq(True)]
    night_stores_by_city = night_stores.groupby("city").size()
    store_cost_per_store_night = costs[
        "night_store_cost_per_store_per_night_inr"
    ]

    def contribution_margin_per_order(frame: pd.DataFrame) -> float:
        if frame.empty:
            return float("nan")
        order_costs = (
            frame["net_revenue"]
            - frame["rider_cost_per_order"]
            - frame["packaging_cost"]
        )
        return float(order_costs.mean())

    all_city_night_store_cost = (
        len(night_stores) * len(night_dates) * store_cost_per_store_night
    )
    night_cm = (
        contribution_margin_per_order(night_orders)
        - all_city_night_store_cost / night_count
        if night_count
        else float("nan")
    )
    day_cm = contribution_margin_per_order(day_orders)

    city_night_cm = {}
    for city, frame in night_orders.groupby("city"):
        city_cost = (
            night_stores_by_city.get(city, 0)
            * len(night_dates)
            * store_cost_per_store_night
        )
        city_night_cm[city] = (
            contribution_margin_per_order(frame) - city_cost / len(frame)
        )

    net_gmv = (
        since_launch.groupby("city")["gmv"].sum()
        .add(refunds.groupby("original_city")["gmv"].sum(), fill_value=0)
        .sort_values(ascending=False)
        .rename("net_gmv")
        .rename_axis("city")
        .reset_index()
    )

    aov = since_launch.groupby("is_night")["gmv"].mean()
    on_time = since_launch.groupby("is_night")["on_time"].mean() * 100
    gross_gmv = since_launch.groupby("is_night")["gmv"].sum()
    refund_gmv = (
        refunds.groupby("original_is_night")["gmv"]
        .apply(lambda values: values.abs().sum())
    )
    refund_rate = refund_gmv.div(gross_gmv).mul(100)

    night_customer_counts = night_orders.groupby("customer_id").size()
    repeat_rate = (
        night_customer_counts.gt(1).mean() * 100
        if not night_customer_counts.empty
        else float("nan")
    )

    experiment_orders = night_orders[["customer_id", "order_id"]].merge(
        assignment, on="customer_id", how="inner", validate="many_to_one"
    )
    assigned_users = assignment.groupby("experiment_group").size()
    night_orders_by_group = experiment_orders.groupby("experiment_group").size()
    orders_per_user = night_orders_by_group.reindex(
        assigned_users.index, fill_value=0
    ).div(assigned_users)
    lift = (
        (orders_per_user["free_delivery"] / orders_per_user["control"] - 1) * 100
        if {"free_delivery", "control"}.issubset(orders_per_user.index)
        and orders_per_user["control"] != 0
        else float("nan")
    )

    return {
        "delivered_count": len(data["delivered"]),
        "net_gmv": net_gmv,
        "night_share": (
            night_count / len(since_launch) * 100 if len(since_launch) else float("nan")
        ),
        "aov": aov,
        "on_time": on_time,
        "night_cm": night_cm,
        "day_cm": day_cm,
        "city_night_cm": pd.Series(city_night_cm, name="cm_per_night_order")
        .sort_values(),
        "repeat_rate": repeat_rate,
        "refund_rate": refund_rate,
        "duplicate_count": data["raw_row_count"] - len(data["orders"]),
        "utc_row_count": data["utc_row_count"],
        "orders_per_user": orders_per_user,
        "experiment_lift": lift,
        "since_launch": since_launch,
        "night_dates_count": len(night_dates),
    }


def format_inr(value: float) -> str:
    return "—" if pd.isna(value) else f"₹{value:,.2f}"


def main() -> None:
    st.set_page_config(page_title="Zippto Night Owl", page_icon="🦉", layout="wide")
    st.title("Zippto Night Owl")
    st.caption(
        "Night-delivery performance dashboard · Night is 00:00–04:00 IST · "
        "Since launch is 28 September 2026 onward."
    )
    if st.sidebar.button("Refresh data"):
        load_data.clear()
        st.rerun()
    st.sidebar.caption("Refresh after replacing any source CSV files.")

    try:
        data = load_data()
        metrics = calculate_metrics(data)
    except (FileNotFoundError, KeyError, ValueError) as error:
        st.error(f"Could not load or calculate the dashboard: {error}")
        st.stop()

    overview, profitability, customers, quality = st.tabs(
        ["Overview", "Profitability", "Customers & experiment", "Data quality"]
    )

    with overview:
        total_orders, night_share, night_aov, day_aov = st.columns(4)
        total_orders.metric("Clean delivered orders", f"{metrics['delivered_count']:,}")
        night_share.metric("Night-order share since launch", f"{metrics['night_share']:.2f}%")
        night_aov.metric("Night AOV", format_inr(metrics["aov"].get(True, float("nan"))))
        day_aov.metric("Day AOV", format_inr(metrics["aov"].get(False, float("nan"))))

        st.subheader("Net GMV by city since launch")
        city_gmv = metrics["net_gmv"].set_index("city")
        st.bar_chart(city_gmv, y="net_gmv", horizontal=True)
        st.dataframe(
            metrics["net_gmv"].style.format({"net_gmv": "₹{:,.2f}"}),
            use_container_width=True,
            hide_index=True,
        )

        st.subheader("On-time delivery")
        on_time_rows = pd.DataFrame(
            {
                "Period": ["Day", "Night"],
                "On-time orders (%)": [
                    metrics["on_time"].get(False, float("nan")),
                    metrics["on_time"].get(True, float("nan")),
                ],
            }
        ).set_index("Period")
        st.bar_chart(on_time_rows)

    with profitability:
        night_cm_col, day_cm_col, city_cm_col = st.columns(3)
        night_cm_col.metric("Night contribution / order", format_inr(metrics["night_cm"]))
        day_cm_col.metric("Day contribution / order", format_inr(metrics["day_cm"]))
        if metrics["city_night_cm"].empty:
            city_cm_col.metric("Lowest city night contribution", "—")
        else:
            lowest_city = metrics["city_night_cm"].idxmin()
            city_cm_col.metric(
                "Lowest city night contribution",
                lowest_city,
                format_inr(metrics["city_night_cm"].loc[lowest_city]),
            )

        st.caption(
            f"Night-store costs include {metrics['night_dates_count']:,} calendar "
            "nights since launch, including nights with no orders."
        )
        city_cm_table = metrics["city_night_cm"].rename_axis("city").reset_index()
        st.bar_chart(city_cm_table.set_index("city"), horizontal=True)
        st.dataframe(
            city_cm_table.style.format({"cm_per_night_order": "₹{:,.2f}"}),
            use_container_width=True,
            hide_index=True,
        )

    with customers:
        repeat_col, refund_night_col, refund_day_col = st.columns(3)
        repeat_col.metric("Night repeat rate", f"{metrics['repeat_rate']:.2f}%")
        refund_night_col.metric(
            "Night refund rate",
            f"{metrics['refund_rate'].get(True, float('nan')):.2f}%",
        )
        refund_day_col.metric(
            "Day refund rate",
            f"{metrics['refund_rate'].get(False, float('nan')):.2f}%",
        )

        st.subheader("Night orders per assigned user")
        orders_per_user = metrics["orders_per_user"].rename(
            "Night orders per assigned user"
        ).rename_axis("Experiment group").reset_index()
        st.bar_chart(orders_per_user.set_index("Experiment group"))
        st.metric("Free-delivery lift vs control", f"{metrics['experiment_lift']:.2f}%")

    with quality:
        duplicates_col, utc_col = st.columns(2)
        duplicates_col.metric("Duplicate order rows removed", f"{metrics['duplicate_count']:,}")
        utc_col.metric("Raw UTC-stamped rows", f"{metrics['utc_row_count']:,}")
        st.caption(
            "Duplicate removal prefers the app record when an order appears in "
            "both source systems. UTC-stamped row count is measured before cleaning."
        )


if __name__ == "__main__":
    main()