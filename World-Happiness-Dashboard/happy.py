import io
import re
import requests
import pandas as pd
import plotly.express as px
import streamlit as st

# -----------------------------
# Config
# -----------------------------
st.set_page_config(page_title="World Happiness Dashboard (Cantril Ladder) - Maryam Hussain", layout="wide")

WHR_FIG21_XLSX_URL = "https://files.worldhappiness.report/WHR25_Data_Figure_2.1v3.xlsx"  # official WHR data-sharing file

# -----------------------------
# Helpers
# -----------------------------
@st.cache_data(show_spinner=False)
def download_whr_excel(url: str) -> bytes:
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.content

@st.cache_data(show_spinner=False)
def load_figure21_df(xlsx_bytes: bytes) -> pd.DataFrame:
    """
    Loads WHR Figure 2.1 dataset from the official WHR Excel.
    We try to find the most relevant sheet and normalize column names.
    """
    xls = pd.ExcelFile(io.BytesIO(xlsx_bytes))

    # Heuristic: pick a sheet that contains "Figure 2.1" or "Data" or looks like main table
    sheet_candidates = []
    for s in xls.sheet_names:
        key = s.lower()
        score = 0
        if "figure" in key and "2.1" in key:
            score += 3
        if "data" in key:
            score += 2
        if "table" in key:
            score += 1
        sheet_candidates.append((score, s))
    sheet_candidates.sort(reverse=True)

    best_sheet = sheet_candidates[0][1]
    df = pd.read_excel(io.BytesIO(xlsx_bytes), sheet_name=best_sheet)

    # Clean columns
    df.columns = [str(c).strip() for c in df.columns]

    # Try to find country column
    country_col = None
    for c in df.columns:
        if re.search(r"(country|nation|economy)", c, re.IGNORECASE):
            country_col = c
            break
    if country_col is None:
        # common WHR naming in older datasets is "Country name"
        if "Country name" in df.columns:
            country_col = "Country name"
        else:
            raise ValueError(f"Could not detect a country column in sheet '{best_sheet}'.")

    # Standardize: keep only likely numeric columns + country
    # (We keep everything numeric for flexibility; later user can select columns)
    out = df.copy()
    out.rename(columns={country_col: "Country"}, inplace=True)
    out["Country"] = out["Country"].astype(str).str.strip()

    # Drop blank rows
    out = out[out["Country"].notna() & (out["Country"] != "")]
    return out

@st.cache_data(show_spinner=False)
def add_continent(df: pd.DataFrame) -> pd.DataFrame:
    """
    Adds a continent field using country_converter.
    This avoids needing WHR regions (which aren't always present in Figure 2.1 exports).
    """
    try:
        import country_converter as coco
    except ImportError:
        df["Continent"] = "Unknown"
        return df

    cc = coco.CountryConverter()
    df = df.copy()
    df["Continent"] = cc.convert(names=df["Country"].tolist(), to="continent")
    df["Continent"] = df["Continent"].replace({"not found": "Unknown"})
    return df

def guess_life_ladder_column(df: pd.DataFrame) -> str:
    """
    Attempts to find the Cantril Ladder / life evaluation 3-year average column.
    WHR often labels it as "Life Ladder" or "Life evaluation" or similar.
    """
    candidates = []
    for c in df.columns:
        cl = c.lower()
        if any(k in cl for k in ["life ladder", "life evaluation", "ladder", "happiness score", "cantril"]):
            candidates.append(c)
    # Prefer the most likely "score" column among candidates
    if candidates:
        # Put "life ladder" first if present
        candidates.sort(key=lambda x: ("life ladder" not in x.lower(), len(x)))
        return candidates[0]

    # Fallback: pick the first numeric column
    numeric_cols = [c for c in df.columns if c != "Country" and pd.api.types.is_numeric_dtype(df[c])]
    if not numeric_cols:
        raise ValueError("No numeric columns found to use as a happiness score.")
    return numeric_cols[0]

# -----------------------------
# Load data
# -----------------------------
st.title("World Happiness Dashboard (Cantril Ladder • World Happiness Report) - Maryam Hussain")

with st.spinner("Downloading official WHR Figure 2.1 dataset..."):
    xlsx_bytes = download_whr_excel(WHR_FIG21_XLSX_URL)

with st.spinner("Loading dataset..."):
    raw = load_figure21_df(xlsx_bytes)

df = add_continent(raw)

score_col_default = guess_life_ladder_column(df)
numeric_cols = [c for c in df.columns if c not in ["Country", "Continent"] and pd.api.types.is_numeric_dtype(df[c])]

# -----------------------------
# Sidebar controls
# -----------------------------
st.sidebar.header("Controls")

score_col = st.sidebar.selectbox(
    "Happiness metric (Cantril/Life evaluation column)",
    options=[score_col_default] + [c for c in numeric_cols if c != score_col_default],
    index=0
)

factor_cols = [c for c in numeric_cols if c != score_col]
factor_col = st.sidebar.selectbox(
    "Scatter factor (X-axis)",
    options=factor_cols,
    index=0 if factor_cols else None
)

continents = sorted(df["Continent"].dropna().unique().tolist())
selected_continents = st.sidebar.multiselect(
    "Continents",
    options=continents,
    default=[c for c in continents if c != "Unknown"] if continents else []
)

top_n = st.sidebar.slider("Top/Bottom N countries", min_value=5, max_value=30, value=10, step=1)

# Filter
filtered = df.copy()
if selected_continents:
    filtered = filtered[filtered["Continent"].isin(selected_continents)]

# Ensure numeric
filtered = filtered.dropna(subset=[score_col])
filtered[score_col] = pd.to_numeric(filtered[score_col], errors="coerce")
filtered = filtered.dropna(subset=[score_col])

# Rank
filtered = filtered.sort_values(score_col, ascending=False)
filtered["Rank"] = range(1, len(filtered) + 1)

# -----------------------------
# Layout
# -----------------------------
kpi1, kpi2, kpi3 = st.columns(3)
kpi1.metric("Countries in view", f"{len(filtered):,}")
kpi2.metric("Highest score", f"{filtered[score_col].max():.3f}")
kpi3.metric("Lowest score", f"{filtered[score_col].min():.3f}")

left, right = st.columns([1.2, 1])

# 1) Choropleth Map
with left:
    st.subheader("1) Global map: Cantril Ladder / Life Evaluation")
    # Plotly choropleth expects ISO-3 codes; country_converter can provide them
    try:
        import country_converter as coco
        cc = coco.CountryConverter()
        map_df = filtered.copy()
        map_df["iso_alpha"] = cc.convert(names=map_df["Country"].tolist(), to="ISO3")
        map_df = map_df[map_df["iso_alpha"].notna() & (map_df["iso_alpha"] != "not found")]

        fig_map = px.choropleth(
            map_df,
            locations="iso_alpha",
            color=score_col,
            hover_name="Country",
            hover_data={"Rank": True, score_col: ":.3f", "Continent": True, "iso_alpha": False},
            title="Country life evaluation (3-year average; WHR Figure 2.1 export)",
        )
        fig_map.update_layout(margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig_map, use_container_width=True)
    except Exception as e:
        st.warning(
            "Map needs ISO-3 country codes. Install `country_converter` or check country names.\n\n"
            f"Details: {e}"
        )

# 2) Top/Bottom bar
with right:
    st.subheader("2) Top vs Bottom countries")
    top_df = filtered.head(top_n).copy()
    bottom_df = filtered.tail(top_n).copy().sort_values(score_col, ascending=True)
    tb = pd.concat([top_df.assign(Group="Top"), bottom_df.assign(Group="Bottom")], ignore_index=True)

    fig_bar = px.bar(
        tb,
        x=score_col,
        y="Country",
        color="Group",
        orientation="h",
        hover_data={"Rank": True, "Continent": True, score_col: ":.3f"},
        title=f"Top {top_n} and Bottom {top_n} countries by score",
    )
    fig_bar.update_layout(margin=dict(l=0, r=0, t=40, b=0))
    st.plotly_chart(fig_bar, use_container_width=True)

c1, c2 = st.columns(2)

# 3) Distribution by continent
with c1:
    st.subheader("3) Distribution by continent")
    fig_box = px.box(
        filtered,
        x="Continent",
        y=score_col,
        points="all",
        hover_data={"Country": True, "Rank": True, score_col: ":.3f"},
        title="Score distribution by continent (derived grouping)",
    )
    fig_box.update_layout(margin=dict(l=0, r=0, t=40, b=0))
    st.plotly_chart(fig_box, use_container_width=True)

# 4) Scatter: score vs factor
with c2:
    st.subheader("4) Relationship: Happiness vs explanatory factor")
    if factor_col:
        scat = filtered.dropna(subset=[factor_col]).copy()
        scat[factor_col] = pd.to_numeric(scat[factor_col], errors="coerce")
        scat = scat.dropna(subset=[factor_col])

        fig_scatter = px.scatter(
            scat,
            x=factor_col,
            y=score_col,
            hover_name="Country",
            hover_data={"Rank": True, "Continent": True, factor_col: ":.3f", score_col: ":.3f"},
            title=f"{score_col} vs {factor_col}",
            trendline="ols",
        )
        fig_scatter.update_layout(margin=dict(l=0, r=0, t=40, b=0))
        st.plotly_chart(fig_scatter, use_container_width=True)
    else:
        st.info("No factor columns detected. Check the dataset columns loaded from the WHR Excel.")

st.caption(
    "Data source: World Happiness Report (Figure 2.1 data export). "
    "Happiness metric is based on Cantril Ladder (life evaluation)."
)

