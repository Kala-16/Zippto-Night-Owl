
import streamlit as st
import pandas as pd
from pathlib import Path

# ==========================================
# ZIPPTO NIGHT OWL - NIGHT DELIVERY DASHBOARD
# ==========================================

st.set_page_config(
    page_title="Zippto Night Owl",
    page_icon="🌙",
    layout="wide"
)

LAUNCH_DATE = pd.Timestamp("2026-09-28").date()
DATA_FILE = Path(__file__).parent / "orders.csv.gz"

# ==========================================
# CUSTOM CSS
# ==========================================

st.markdown("""
<style>
.main {
    background-color: #0e1117;
}
[data-testid="stMetric"] {
    background-color: #202633;
    padding: 18px;
    border-radius: 12px;
}
[data-testid="stMetricLabel"] {
    color: #b8c4d9;
}
h1 {
    color: #f5c542;
}
h2, h3 {
    color: #ffffff;
}
</style>
""", unsafe_allow_html=True)


# ==========================================
# LOAD AND CLEAN DATA
# ==========================================

@st.cache_data
def load_data():

    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Cannot find {DATA_FILE.name}. "
            "Upload orders.csv.gz beside app.py."
        )

    df = pd.read_csv(DATA_FILE, compression="gzip")

    required_columns = [
        "order_id", "city", "created_at", "status",
        "gmv", "discount", "delivery_fee",
        "promised_minutes", "delivered_minutes", "is_test"
    ]

    missing = [c for c in required_columns if c not in df.columns]

    if missing:
        raise ValueError(f"Missing dataset columns: {missing}")

    # Convert timestamps to IST.
    # Timestamps ending in Z are UTC.
    # Timestamps without timezone are assumed to be IST.

    raw_time = df["created_at"].astype("string").str.strip()
    utc_mask = raw_time.str.endswith("Z", na=False)

    timestamps = pd.Series(
        pd.NaT,
        index=df.index,
        dtype="datetime64[ns, Asia/Kolkata]"
    )

    timestamps.loc[utc_mask] = (
        pd.to_datetime(
            raw_time.loc[utc_mask],
            utc=True,
            errors="coerce"
        ).dt.tz_convert("Asia/Kolkata")
    )

    timestamps.loc[~utc_mask] = (
        pd.to_datetime(
            raw_time.loc[~utc_mask],
            errors="coerce"
        ).dt.tz_localize(
            "Asia/Kolkata",
            ambiguous="NaT",
            nonexistent="NaT"
        )
    )

    df["created_at"] = timestamps

    # Clean city and status
    df["city"] = (
        df["city"]
        .fillna("Unknown")
        .astype(str)
        .str.strip()
        .str.title()
    )

    city_mapping = {
        "Bangalore": "Bengaluru",
        "Blr": "Bengaluru",
        "Bombay": "Mumbai",
        "Gurgaon": "Gurugram",
        "Hyd": "Hyderabad"
    }

    df["city"] = df["city"].replace(city_mapping)

    df["status"] = (
        df["status"]
        .fillna("UNKNOWN")
        .astype(str)
        .str.strip()
        .str.upper()
    )

    # Remove test orders
    test_values = (
        df["is_test"]
        .astype(str)
        .str.strip()
        .str.lower()
    )

    df = df[
        ~test_values.isin(["true", "1", "yes"])
    ].copy()

    # Convert numeric columns
    numeric_columns = [
        "gmv",
        "discount",
        "delivery_fee",
        "promised_minutes",
        "delivered_minutes"
    ]

    for col in numeric_columns:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Launch date filter
    df = df[
        df["created_at"].notna()
        & (df["created_at"].dt.date >= LAUNCH_DATE)
    ].copy()

    # Night window: 00:00 to 03:59 IST
    df = df[
        (df["created_at"].dt.hour >= 0)
        & (df["created_at"].dt.hour < 4)
    ].copy()

    return df


# ==========================================
# HEADER
# ==========================================

st.title("🌙 ZIPPTO NIGHT OWL")

st.subheader("Night Delivery Performance Dashboard")

st.caption(
    "Night Window: 00:00–04:00 IST | "
    "Launch Date: 28 September 2026 onwards"
)

st.divider()


# ==========================================
# MAIN DASHBOARD
# ==========================================

try:

    df = load_data()

    if df.empty:
        st.warning(
            "No night delivery records available "
            "since the launch date."
        )
        st.stop()

    # ======================================
    # SIDEBAR FILTERS
    # ======================================

    st.sidebar.title("🌙 Dashboard Filters")

    min_date = df["created_at"].dt.date.min()
    max_date = df["created_at"].dt.date.max()

    date_range = st.sidebar.date_input(
        "Select Date Range",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date
    )

    selected_cities = st.sidebar.multiselect(
        "Select Cities",
        options=sorted(df["city"].unique()),
        default=sorted(df["city"].unique())
    )

    filtered = df.copy()

    if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
        start_date, end_date = date_range

        filtered = filtered[
            (filtered["created_at"].dt.date >= start_date)
            & (filtered["created_at"].dt.date <= end_date)
        ]

    filtered = filtered[
        filtered["city"].isin(selected_cities)
    ].copy()

    if filtered.empty:
        st.warning("No orders found for the selected filters.")
        st.stop()

    # ======================================
    # KPI CALCULATIONS
    # ======================================

    total_orders = len(filtered)

    delivered = filtered[
        filtered["status"] == "DELIVERED"
    ]

    cancelled = int(
        (filtered["status"] == "CANCELLED").sum()
    )

    refunded = int(
        (filtered["status"] == "REFUNDED").sum()
    )

    delivered_count = len(delivered)

    avg_delivery = delivered["delivered_minutes"].mean()

    valid_delivery = delivered.dropna(
        subset=["delivered_minutes", "promised_minutes"]
    )

    if len(valid_delivery) > 0:
        on_time_rate = (
            valid_delivery["delivered_minutes"]
            <= valid_delivery["promised_minutes"]
        ).mean() * 100
    else:
        on_time_rate = 0

    total_gmv = filtered["gmv"].sum()

    # ======================================
    # KPI DISPLAY
    # ======================================

    st.header("📊 Night Delivery Overview")

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Total Night Orders",
        f"{total_orders:,}"
    )

    c2.metric(
        "Delivered Orders",
        f"{delivered_count:,}"
    )

    c3.metric(
        "On-Time Delivery",
        f"{on_time_rate:.2f}%"
    )

    c4, c5, c6 = st.columns(3)

    c4.metric(
        "Average Delivery Time",
        f"{avg_delivery:.1f} min"
        if pd.notna(avg_delivery) else "N/A"
    )

    c5.metric(
        "Cancelled Orders",
        f"{cancelled:,}"
    )

    c6.metric(
        "Refunded Orders",
        f"{refunded:,}"
    )

    st.metric(
        "Total Night Order GMV",
        f"₹{total_gmv:,.2f}"
    )

    st.divider()

    # ======================================
    # ORDER STATUS ANALYSIS
    # ======================================

    st.header("📦 Order Status Analysis")

    status_data = (
        filtered["status"]
        .value_counts()
        .rename_axis("Status")
        .reset_index(name="Orders")
    )

    col1, col2 = st.columns(2)

    with col1:
        st.bar_chart(
            status_data.set_index("Status")["Orders"]
        )

    with col2:
        st.dataframe(
            status_data,
            use_container_width=True,
            hide_index=True
        )

    st.divider()

    # ======================================
    # CITY PERFORMANCE
    # ======================================

    st.header("🏙️ City-wise Performance")

    city_performance = (
        filtered.groupby("city")
        .agg(
            Total_Orders=("order_id", "count"),
            Delivered_Orders=(
                "status",
                lambda x: (x == "DELIVERED").sum()
            ),
            Average_Delivery_Minutes=(
                "delivered_minutes", "mean"
            ),
            Total_GMV=("gmv", "sum")
        )
        .reset_index()
    )

    city_performance[
        "Average_Delivery_Minutes"
    ] = city_performance[
        "Average_Delivery_Minutes"
    ].round(2)

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Orders by City")

        st.bar_chart(
            city_performance.set_index("city")["Total_Orders"]
        )

    with col2:
        st.subheader("Delivered Orders by City")

        st.bar_chart(
            city_performance.set_index("city")["Delivered_Orders"]
        )

    st.dataframe(
        city_performance,
        use_container_width=True,
        hide_index=True
    )

    st.divider()

    # ======================================
    # DAILY ORDER TREND
    # ======================================

    st.header("📈 Daily Night Order Trend")

    daily_orders = (
        filtered.assign(
            Order_Date=filtered["created_at"].dt.strftime("%Y-%m-%d")
        )
        .groupby("Order_Date")
        .size()
        .reset_index(name="Total Orders")
    )

    st.line_chart(
        daily_orders.set_index("Order_Date")
    )

    st.divider()

    # ======================================
    # HOURLY ANALYSIS
    # ======================================

    st.header("🕒 Hourly Night Order Analysis")

    hourly_orders = (
        filtered.assign(
            Hour=filtered["created_at"].dt.hour
        )
        .groupby("Hour")
        .size()
        .reindex(range(4), fill_value=0)
    )

    hourly_orders.index = [
        "12 AM", "1 AM", "2 AM", "3 AM"
    ]

    st.bar_chart(hourly_orders)

    st.divider()

    # ======================================
    # DELIVERY PERFORMANCE
    # ======================================

    st.header("🚴 Delivery Performance")

    if not valid_delivery.empty:

        delivery_analysis = valid_delivery[
            ["order_id", "city", "delivered_minutes",
             "promised_minutes"]
        ].copy()

        delivery_analysis["Delivery_Result"] = (
            delivery_analysis["delivered_minutes"]
            <= delivery_analysis["promised_minutes"]
        ).map({
            True: "On Time",
            False: "Late"
        })

        delivery_counts = (
            delivery_analysis["Delivery_Result"]
            .value_counts()
        )

        st.bar_chart(delivery_counts)

        st.dataframe(
            delivery_analysis,
            use_container_width=True,
            hide_index=True
        )

    else:
        st.info("No valid delivered-order timing data available.")

    st.divider()

    # ======================================
    # COMPLETE DATA TABLE
    # ======================================

    st.header("📋 Night Orders Dataset")

    st.write(
        f"Showing {len(filtered):,} filtered night orders."
    )

    st.dataframe(
        filtered,
        use_container_width=True,
        hide_index=True
    )

    # ======================================
    # DOWNLOAD
    # ======================================

    csv_data = filtered.to_csv(
        index=False
    ).encode("utf-8")

    st.download_button(
        label="⬇️ Download Night Orders CSV",
        data=csv_data,
        file_name="zippto_night_orders.csv",
        mime="text/csv"
    )

    st.success("Dashboard loaded successfully!")

except FileNotFoundError as error:
    st.error(str(error))

except Exception as error:
    st.error(
        f"Could not load or calculate the dashboard: {error}"
    )
    st.exception(error)
