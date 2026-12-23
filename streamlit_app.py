"""Bookmaker odds -> outcome probabilities and the best pick in the prediction game.

Run:  streamlit run streamlit_app.py
"""
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from match_odds import CRITERIA, DEFAULT_POINTS, METHODS, SOURCES, MatchOdds
from superbet import (
    DEFAULT_IDS,
    MAX_IDS,
    clean_event_data_superbet,
    details_to_info,
    event_info,
    iter_matches,
    parse_event_ids,
)

EXAMPLE = Path(__file__).with_name("match.json")
EXAMPLE_KEY = "example"
FILE_PREFIX = "file:"  # key of a match loaded from disk: "file:<file name>"
MARKET_KEYS = ("Outcome", "Handicap", "Exact Score")
METHOD_LABELS = {"proportional": "Proportional", "shin": "Shin", "power": "Power"}
CRITERION_LABELS = {
    "expected_points": "Most points on average",
    "p_result": "Most likely to hit the result",
    "p_goal_diff": "Most likely to hit the goal difference",
    "p_exact": "Most likely to hit the exact score",
}
SORT_LABELS = {
    "expected_points": "Average points",
    "p_result": "Result",
    "p_goal_diff": "Goal difference",
    "p_exact": "Exact score",
}
SOURCE_LABELS = {"exact_score": "Exact score", "outcome": "1X2", "handicap": "Handicap"}
# prediction game: preselected sources of the result and goal difference chances
PREFERRED_SOURCES = {"result": "outcome", "goal_diff": "handicap"}

# every source keeps the same colour on all charts
SOURCE_COLORS = {"1X2": "#257de0", "Handicap": "#f47230", "Exact score": "#00b894"}
SINGLE_COLOR = "#257de0"
HEAT_RANGE = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
INK = "#191919"

st.set_page_config(page_title="Odds → probabilities", page_icon="⚽", layout="wide")


# ----------------------------------------------------------------------
# Matches in the session
# ----------------------------------------------------------------------

def example():
    with EXAMPLE.open(encoding="utf-8") as f:
        data = json.load(f)
    info = {"event_id": None, "name": "Example (match.json)", "start": None}
    return data, info, None  # the example has no raw API data


def fetch_all(event_ids):
    """Iterates over the IDs; stores loaded matches and skipped IDs in the session."""
    matches, skipped = {}, []
    progress = st.progress(0.0, text="Connecting to Superbet...")
    for done, (event_id, data, info, event, error) in enumerate(iter_matches(event_ids), 1):
        if error:
            skipped.append((event_id, error))
        else:
            matches[event_id] = (data, info, event)
        progress.progress(
            done / len(event_ids),
            text=f"IDs checked: {done} of {len(event_ids)} · matches loaded: {len(matches)}",
        )
    progress.empty()

    st.session_state["matches"] = matches
    st.session_state["skipped"] = skipped
    st.session_state["checked"] = len(event_ids)
    st.session_state["version"] += 1  # new data -> fresh odds editors
    if matches:
        st.session_state["selected"] = next(iter(matches))


def read_match_file(file_name, content):
    """JSON file from disk -> (data, info, event).

    Understands both files that can be downloaded from the Odds tab: the cleaned
    one (match.json format) and the whole API JSON, which is cleaned the same way as
    when fetching.
    """
    try:
        loaded = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"Not a valid JSON file ({e}).")
    if isinstance(loaded, list) and loaded:
        loaded = loaded[0]  # list of events, as in the API's "data:" line
    if not isinstance(loaded, dict):
        raise ValueError("The file should contain a dict of odds or a match from the API.")

    if "markets" in loaded:  # whole API JSON
        try:
            data = clean_event_data_superbet(loaded)
        except KeyError as e:
            raise ValueError(f"Unexpected API data format (missing field {e}).")
        return data, event_info(loaded, loaded.get("event_id", file_name)), loaded

    data = {key: loaded[key] for key in MARKET_KEYS if key in loaded}
    if not data:
        raise ValueError(
            "No Outcome, Handicap or Exact Score keys (match.json format) and no API markets."
        )
    try:
        MatchOdds.from_dict(data)  # check that the odds can be loaded
    except (ValueError, TypeError, AttributeError) as e:
        raise ValueError(f"The odds in the file have a wrong format ({e}).")
    # ID from the file name, e.g. match_16299757.json
    prefix, _, rest = file_name.removesuffix(".json").partition("_")
    event_id = rest if prefix in ("match", "mecz", "superbet") and rest.isdigit() else None
    info = details_to_info(loaded, event_id)
    if not loaded.get("Name"):  # older files without match details
        info["name"] = file_name
    kept = {key: loaded[key] for key in ("Name", "Date") if key in loaded}
    return {**kept, **data}, info, None  # keep the details for the next download


def load_file():
    """File uploader callback: loads the match and selects it in the list."""
    uploaded = st.session_state.get("upload")
    if uploaded is None:
        return  # uploader cleared; the loaded match stays in the list
    try:
        match = read_match_file(uploaded.name, uploaded.getvalue())
    except ValueError as e:
        st.session_state["upload_error"] = f"Could not load {uploaded.name}: {e}"
        return
    key = FILE_PREFIX + uploaded.name
    st.session_state["files"][key] = match
    st.session_state["upload_error"] = None
    st.session_state["version"] += 1  # new data -> fresh odds editors
    st.session_state["selected"] = key


def match_label(key, info):
    start = f" · {info['start'][:16]}" if info.get("start") else ""
    source = " · From file" if key.startswith(FILE_PREFIX) else ""
    return f"{info['name']}{start}{source}"


st.session_state.setdefault("matches", {})
st.session_state.setdefault("files", {})
st.session_state.setdefault("skipped", [])
st.session_state.setdefault("version", 0)

with st.sidebar:
    st.header("Matches")
    with st.form("fetch", border=False):
        raw_ids = st.text_area(
            "Match IDs",
            value=DEFAULT_IDS,
            placeholder="E.g. 15308942, 15308943\n15308950",
            help=(
                "Match numbers separated by a space, a new line or a comma. "
                f"IDs contain digits only. At most {MAX_IDS} IDs at once."
            ),
        )
        submitted = st.form_submit_button("Fetch odds", type="primary", width="stretch")
    if submitted:
        try:
            event_ids = parse_event_ids(raw_ids)
        except ValueError as e:
            st.error(str(e))
        else:
            fetch_all(event_ids)

    if "checked" in st.session_state:
        loaded, skipped = len(st.session_state["matches"]), st.session_state["skipped"]
        st.caption(f"IDs checked: {st.session_state['checked']} · matches loaded: {loaded}")
        if skipped:
            with st.expander(f"Skipped IDs ({len(skipped)})"):
                st.dataframe(
                    pd.DataFrame(skipped, columns=["ID", "Reason"]), hide_index=True, width="stretch"
                )

    st.file_uploader(
        "Or load a JSON file from disk",
        type="json",
        key="upload",
        on_change=load_file,
        help=(
            "The cleaned match_<ID>.json or the full superbet_<ID>.json from the Odds tab, "
            "or a match.json saved in the notebook."
        ),
    )
    if st.session_state.get("upload_error"):
        st.error(st.session_state["upload_error"])

    choices = {**st.session_state["matches"], **st.session_state["files"]}
    if EXAMPLE.exists():
        choices[EXAMPLE_KEY] = example()
    if not choices:
        st.info("Enter match IDs or load a JSON file.")
        st.stop()
    if st.session_state.get("selected") not in choices:
        st.session_state["selected"] = next(iter(choices))
    labels = {key: match_label(key, info) for key, (_, info, _) in choices.items()}
    selected = st.selectbox("Match", list(choices), format_func=labels.get, key="selected")

    st.divider()
    method = st.selectbox(
        "Overround removal",
        METHODS,
        index=METHODS.index("shin"),
        format_func=METHOD_LABELS.get,
        help=(
            "How to turn odds into probabilities. Proportional divides 1/odds by their sum; "
            "Shin and power cut long odds harder (e.g. rare exact scores)."
        ),
    )

data, info, event = choices[selected]
# editor key: separate for every match; "resets" bumps it to drop manual edits
resets = st.session_state.setdefault("resets", {})
version = f"{st.session_state['version']}_{selected}_{resets.get(selected, 0)}"


def reset_odds():
    """Drops manual edits: the editors start again from the loaded data."""
    resets[selected] = resets.get(selected, 0) + 1


# ----------------------------------------------------------------------
# Odds editors
# ----------------------------------------------------------------------

def odds_column(label):
    return st.column_config.NumberColumn(label, min_value=1.01, step=0.01, format="%.2f")


def edit_outcome(odds):
    sides = ("1", "X", "2")
    frame = pd.DataFrame([{side: (odds or {}).get(side) for side in sides}], dtype=float)
    edited = st.data_editor(
        frame,
        key=f"outcome_{version}",
        hide_index=True,
        column_config={side: odds_column(side) for side in sides},
    )
    row = edited.iloc[0]
    return None if row.isna().any() else {side: float(row[side]) for side in sides}


def edit_handicap(lines):
    rows = [
        {"line": float(line), "home": home, "away": away}
        for line, (home, away) in (lines or {}).items()
    ]
    frame = pd.DataFrame(rows, columns=["line", "home", "away"], dtype=float)
    edited = st.data_editor(
        frame,
        key=f"handicap_{version}",
        hide_index=True,
        num_rows="dynamic",
        column_config={
            "line": st.column_config.NumberColumn(
                "Home line",
                step=0.5,
                format="%+.1f",
                help="E.g. -1.5: the home team must win by at least two goals.",
            ),
            "home": odds_column("Home"),
            "away": odds_column("Away"),
        },
    ).dropna()
    if edited.empty:
        return None
    return {
        str(float(row["line"])): [float(row["home"]), float(row["away"])]
        for _, row in edited.sort_values("line").iterrows()
    }


def edit_exact_score(scores):
    parsed = {}
    for score, price in (scores or {}).items():
        home, away = score.split(":")
        parsed[int(home), int(away)] = price
    size = max([7, *(h for h, _ in parsed), *(a for _, a in parsed)]) + 1
    goals = [str(g) for g in range(size)]
    frame = pd.DataFrame(
        [[parsed.get((h, a)) for a in range(size)] for h in range(size)],
        index=pd.Index(goals, name="Home \\ away"),
        columns=goals,
        dtype=float,
    )
    edited = st.data_editor(
        frame,
        key=f"exact_{version}",
        column_config={g: odds_column(g) for g in goals},
    )
    result = {}
    for home, row in edited.iterrows():
        for away, price in row.items():
            if pd.notna(price):
                result[f"{home}:{away}"] = float(price)
    return result or None


# ----------------------------------------------------------------------
# Charts
# ----------------------------------------------------------------------

def bar_chart(frame, x, y, x_title, y_title, y_format):
    """Single-series bar chart."""
    return (
        alt.Chart(frame)
        .mark_bar(color=SINGLE_COLOR, cornerRadiusEnd=4, width=alt.RelativeBandSize(0.6))
        .encode(
            x=alt.X(f"{x}:N", sort=None, title=x_title, axis=alt.Axis(labelAngle=0)),
            y=alt.Y(f"{y}:Q", title=y_title, axis=alt.Axis(format=y_format)),
            tooltip=[
                alt.Tooltip(f"{x}:N", title=x_title),
                alt.Tooltip(f"{y}:Q", title=y_title, format=y_format),
            ],
        )
        .properties(height=260)
    )


def grouped_chart(estimates, order, x_title):
    """Grouped bars: the same probability estimated from different markets."""
    frame = pd.DataFrame(
        [
            {"x": label, "source": source, "p": p}
            for source, probs in estimates.items()
            for label, p in probs.items()
        ]
    )
    sources = list(estimates)
    return (
        alt.Chart(frame)
        .mark_bar(cornerRadiusEnd=4)
        .encode(
            x=alt.X("x:N", sort=order, title=x_title, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("source:N", sort=sources, scale=alt.Scale(paddingInner=0.15)),
            y=alt.Y("p:Q", title="Probability", axis=alt.Axis(format="%")),
            color=alt.Color(
                "source:N",
                title="Source",
                scale=alt.Scale(domain=sources, range=[SOURCE_COLORS[s] for s in sources]),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=[
                alt.Tooltip("source:N", title="Source"),
                alt.Tooltip("x:N", title=x_title),
                alt.Tooltip("p:Q", title="Probability", format=".1%"),
            ],
        )
        .properties(height=320)
    )


def heatmap(frame, value, value_format, value_title, label_min, highlight=None):
    """Home goals x away goals grid; numbers only in the more important cells."""
    base = alt.Chart(frame).encode(
        x=alt.X("away:O", title="Away goals", axis=alt.Axis(labelAngle=0, orient="top")),
        y=alt.Y("home:O", title="Home goals"),
    )
    cells = base.mark_rect(stroke="white", strokeWidth=2).encode(
        color=alt.Color(
            f"{value}:Q",
            title=value_title,
            scale=alt.Scale(range=HEAT_RANGE),
            legend=alt.Legend(format=value_format),
        ),
        tooltip=[
            alt.Tooltip("score:N", title="Score"),
            alt.Tooltip(f"{value}:Q", title=value_title, format=value_format),
        ],
    )
    dark = frame[value].max() * 0.5
    labels = (
        base.mark_text(fontSize=11)
        .encode(
            text=alt.Text(f"{value}:Q", format=value_format),
            color=alt.condition(alt.datum[value] > dark, alt.value("white"), alt.value(INK)),
        )
        .transform_filter(alt.datum[value] >= label_min)
    )
    layers = [cells, labels]
    if highlight:
        layers.append(
            base.mark_rect(filled=False, stroke=INK, strokeWidth=2.5).transform_filter(
                alt.datum.score == highlight
            )
        )
    return alt.layer(*layers).properties(height=380)


def diff_sort_key(label):
    """Order of the goal difference buckets: "<=-3", "-2", ..., "3", ">=4"."""
    if label.startswith("<="):
        return int(label[2:]) - 0.5
    if label.startswith(">="):
        return int(label[2:]) + 0.5
    return int(label.split("..")[0])


def collect(sources):
    """Calls every estimate; notes any missing market below the chart."""
    estimates = {}
    for name, estimate in sources.items():
        try:
            estimates[name] = estimate()
        except ValueError as e:
            st.caption(f"Skipped source {name}: {e}")
    if not estimates:
        raise ValueError("None of this match's markets is enough for this.")
    return estimates


def percent(frame):
    return frame.style.format("{:.1%}", na_rep="–")


# ----------------------------------------------------------------------
# Tabs
# ----------------------------------------------------------------------

def odds_summary(match):
    """Overrounds of the markets, shown above the odds editors."""
    tiles = []
    if match.outcome:
        tiles.append(("1X2 overround", f"{match.overround_outcome():.2%}", "Sum of 1/odds for 1, X, 2 minus 100%."))
    if match.handicap:
        lines = match.overround_handicap().values()
        tiles.append((
            "Handicap overround",
            f"{min(lines):.1%} – {max(lines):.1%}",
            "Every line is a separate bet, so this is a range. Details in the Overround tab.",
        ))
    if match.exact_score:
        tiles.append((
            "Exact score overround",
            f"{match.overround_exact_score():.2%}",
            "Based only on the scores on offer; the missing ones are very unlikely.",
        ))
    for column, (label, value, help_text) in zip(st.columns(max(len(tiles), 1)), tiles):
        column.metric(label, value, help=help_text, border=True)

    if match.handicap:
        try:
            match.goal_diff_from_handicap(method)
        except ValueError as error:
            st.warning(f"{error} The handicap is skipped in the other tabs.", icon=":material/warning:")


def overround_tab(match):
    overrounds = match.overrounds()
    if not overrounds and not match.handicap:
        raise ValueError("There are no markets.")
    if overrounds:
        for column, (market, value) in zip(st.columns(len(overrounds)), overrounds.items()):
            column.metric(market, f"{value:.2%}", border=True)

    if match.handicap:
        lines = match.overround_handicap()
        frame = pd.DataFrame({"line": [f"{line:+.1f}" for line in lines], "overround": list(lines.values())})
        st.subheader("Overround of every handicap line")
        st.caption(
            "Every line is a separate two-way bet, so it has its own overround. "
            "There is no single handicap overround."
        )
        st.altair_chart(
            bar_chart(frame, "line", "overround", "Handicap line (home)", "Overround", ".1%"),
            width="stretch",
        )

    with st.expander("How is this calculated?"):
        st.markdown(
            "Odds of $k$ imply a probability of $1/k$. Without an overround these would sum to 1; "
            "the excess is the bookmaker's overround:\n\n"
            "$$\\text{overround} = \\sum_i \\frac{1}{k_i} - 1$$\n\n"
            "The exact score market has dozens of entries, so the overround is spread over many "
            "unlikely scores and can be several times higher than for 1X2."
        )


def result_tab(match):
    estimates = collect({
        "1X2": lambda: match.result_from_outcome(method),
        "Handicap": lambda: match.result_from_handicap(method),
        "Exact score": lambda: match.result_from_exact_score(method),
    })
    table = pd.DataFrame(estimates).T[["1", "X", "2"]]

    left, right = st.columns([3, 2])
    with left:
        st.altair_chart(grouped_chart(estimates, ["1", "X", "2"], "Result"), width="stretch")
    with right:
        st.markdown("**Probability**")
        st.dataframe(percent(table))
        st.markdown("**Fair odds**")
        fair = 1 / table
        if match.outcome:
            fair.loc["Bookmaker (with overround)"] = [match.outcome[side] for side in ("1", "X", "2")]
        st.dataframe(fair.style.format("{:.2f}"))

    with st.expander("How is this calculated?"):
        st.markdown(
            "- **1X2** – the 1, X, 2 odds with the overround removed.\n"
            "- **Handicap** – line −0.5 is the bet “home team wins” and line +0.5 is "
            "“home team does not lose”. They give P(1) and P(1 or X); the draw is the difference.\n"
            "- **Exact score** – the summed probabilities of all scores with a home win, "
            "a draw and an away win.\n\n"
            "If the three sources give similar numbers, the markets are consistent."
        )


def diff_tab(match):
    low = high = None
    if match.handicap:
        lines = list(match.handicap)
        low, high = round(-0.5 - max(lines)), round(0.5 - min(lines))
    estimates = collect({
        "Handicap": lambda: match.goal_diff_from_handicap(method),
        "Exact score": lambda: match.goal_diff_from_exact_score(method, low, high),
    })
    labels = sorted({label for probs in estimates.values() for label in probs}, key=diff_sort_key)

    st.altair_chart(
        grouped_chart(estimates, labels, "Goal difference (home − away)"), width="stretch"
    )
    st.dataframe(percent(pd.DataFrame(estimates).reindex(labels).T))

    with st.expander("How is this calculated?"):
        st.markdown(
            "Handicap line $h$ wins for the home side when the goal difference "
            "$D > -h$. So line −1.5 is the bet $D \\ge 2$ and line +0.5 is $D \\ge 0$. "
            "Successive lines give $P(D \\ge k)$, and the gap between neighbouring values is "
            "the probability of one particular goal difference.\n\n"
            "From the exact score we sum the scores with the same difference (e.g. 1:0, 2:1, 3:2 for +1). "
            "The outer buckets match the most extreme handicap lines."
        )


def score_tab(match):
    probs = match.exact_score_from_exact_score(method)
    rows = []
    for score, p in probs.items():
        home, away = (int(g) for g in score.split(":"))
        rows.append({"home": home, "away": away, "score": score, "p": p})
    frame = pd.DataFrame(rows)

    left, right = st.columns([3, 2])
    with left:
        st.altair_chart(
            heatmap(frame, "p", ".1%", "Probability", label_min=0.01), width="stretch"
        )
    with right:
        st.markdown("**10 most likely scores**")
        top = frame.sort_values("p", ascending=False).head(10)
        table = pd.DataFrame({
            "Score": top["score"],
            "Probability": top["p"],
            "Fair odds": 1 / top["p"],
            "Bookmaker odds": [match.exact_score[h, a] for h, a in zip(top["home"], top["away"])],
        })
        st.dataframe(
            table.style.format({
                "Probability": "{:.1%}",
                "Fair odds": "{:.2f}",
                "Bookmaker odds": "{:.2f}",
            }),
            hide_index=True,
        )


def game_tab(match):
    c1, c2, c3, c4 = st.columns(4)
    points = {
        "result": c1.number_input("Points for the result", 0, 100, DEFAULT_POINTS["result"]),
        "goal_diff": c2.number_input("Points for the goal difference", 0, 100, DEFAULT_POINTS["goal_diff"]),
        "exact": c3.number_input("Points for the exact score", 0, 100, DEFAULT_POINTS["exact"]),
    }
    c4.write("")  # align with the inputs next to it
    cumulative = c4.checkbox(
        "Points add up",
        help="E.g. an exact score = 1 + 3 + 5 = 9 pts. By default only the highest reward counts.",
    )
    sources = {}
    result_column, diff_column, exact_column = st.columns(3)
    for column, (key, label) in zip(
        (result_column, diff_column),
        (("result", "Chance of the 1X2 result from"), ("goal_diff", "Chance of the goal difference from")),
    ):
        available = []  # markets that can give this chance (missing market or inconsistent lines -> no)
        for source in SOURCES[key]:
            try:
                match.best_prediction(method=method, sources={key: source})
                available.append(source)
            except ValueError:
                pass
        preferred = PREFERRED_SOURCES[key]  # default source, if this match has its market
        sources[key] = column.selectbox(
            label,
            available,
            index=available.index(preferred) if preferred in available else 0,
            format_func=SOURCE_LABELS.get,
        )
    # only the exact score market prices single scores, so there is nothing to choose
    exact_column.selectbox(
        "Chance of the exact score from",
        ["exact_score"],
        format_func=SOURCE_LABELS.get,
        disabled=True,
    )
    rules = {"points": points, "method": method, "cumulative": cumulative, "sources": sources}

    for column, (criterion, row) in zip(st.columns(4), match.best_predictions(**rules).items()):
        with column.container(border=True):
            st.metric(CRITERION_LABELS[criterion], row["prediction"])
            if criterion == "expected_points":
                st.caption(f"Average {row['expected_points']:.2f} pts")
            else:
                st.caption(f"Chance {row[criterion]:.1%} · average {row['expected_points']:.2f} pts")

    table = match.predictions_table(**rules)
    best = table[0]
    left, right = st.columns([3, 2])
    with left:
        st.subheader("Average points for every prediction")
        frame = pd.DataFrame(table).drop(columns="distribution").rename(columns={"prediction": "score"})
        frame["home"] = [int(s.split(":")[0]) for s in frame["score"]]
        frame["away"] = [int(s.split(":")[1]) for s in frame["score"]]
        st.altair_chart(
            heatmap(
                frame,
                "expected_points",
                ".2f",
                "Average points",
                label_min=best["expected_points"] * 0.5,
                highlight=best["prediction"],
            ),
            width="stretch",
        )
        st.caption(f"The outlined cell is the prediction with the highest average: {best['prediction']}.")
    with right:
        st.subheader("Check your prediction")
        expected = {row["prediction"]: row["expected_points"] for row in table}
        choice = st.selectbox(
            "Your prediction",
            list(expected),
            format_func=lambda s: f"{s}  (average {expected[s]:.2f} pts)",
            key=f"choice_{version}",
        )
        if choice == best["prediction"]:
            st.metric("Average points", f"{expected[choice]:.3f}")
            st.caption("This prediction has the highest average.")
        else:
            st.metric(
                "Average points",
                f"{expected[choice]:.3f}",
                delta=f"{expected[choice] - best['expected_points']:.3f} vs {best['prediction']}",
            )
        distribution = match.points_distribution(choice, **rules)
        frame = pd.DataFrame({"points": [f"{p} pts" for p in distribution], "p": list(distribution.values())})
        st.altair_chart(
            bar_chart(frame, "points", "p", "Points earned", "Probability", ".1%"),
            width="stretch",
        )

    st.subheader("All predictions")
    sort_by = st.radio("Sort by", CRITERIA, format_func=SORT_LABELS.get, horizontal=True)
    frame = pd.DataFrame(match.predictions_table(**rules, sort_by=sort_by)).drop(columns="distribution")
    for column in ("p_result", "p_goal_diff", "p_exact"):
        frame[column] *= 100
    progress = {"format": "%.1f%%", "min_value": 0, "max_value": 100}
    st.dataframe(
        frame,
        hide_index=True,
        column_config={
            "prediction": st.column_config.TextColumn("Prediction"),
            "expected_points": st.column_config.NumberColumn("Average points", format="%.3f"),
            "p_result": st.column_config.ProgressColumn("Result hit", **progress),
            "p_goal_diff": st.column_config.ProgressColumn("Goal difference hit", **progress),
            "p_exact": st.column_config.ProgressColumn("Exact score hit", **progress),
        },
    )

    with st.expander("How is this calculated?"):
        st.markdown(
            "A prediction earns the highest matching reward (unless you choose to add points up). "
            "With the default 1 / 3 / 5 pts, the average points of a prediction are:\n\n"
            "$$E = 5\\,P(\\text{exact}) + 3\\,[P(\\text{difference}) - P(\\text{exact})] "
            "+ 1\\,[P(\\text{result}) - P(\\text{difference})]$$\n\n"
            "Every home-win prediction has the same chance of hitting the result, "
            "so ties within a criterion go to the prediction with the higher average. "
            "The chance of hitting the exact score comes from the exact score market; the "
            "chances of hitting the result and the goal difference come from the markets "
            "chosen above. The handicap gives $P(D = d) = P(D \\ge d) - P(D \\ge d + 1)$ only "
            "between its outermost lines; a bigger difference (e.g. 4:0) comes from the exact "
            "score market. If the markets disagree, the chances are kept in order "
            "exact score ≤ difference ≤ result, because the right score always gives the right "
            "difference, and the right difference the right result."
        )


# ----------------------------------------------------------------------
# Page
# ----------------------------------------------------------------------

st.title(info["name"])
details = [
    f"ID {info['event_id']}" if info.get("event_id") else None,
    f"Kick-off {info['start']} UTC" if info.get("start") else None,
    f"Overround removal method: {METHOD_LABELS[method]}",
]
st.caption(" · ".join(d for d in details if d))

tabs = st.tabs(["Odds", "Overround", "1X2 result", "Goal difference", "Exact score", "Prediction game"])

with tabs[0]:
    downloads = st.container()  # buttons on top; filled once the edited odds are ready
    summary = st.container()  # overrounds of the odds as edited below
    st.caption("You can edit the odds by hand – the other tabs update right away.")
    left, right = st.columns([2, 3])
    with left:
        st.subheader("Match (1X2)")
        outcome = edit_outcome(data.get("Outcome"))
        st.subheader("Handicap")
        handicap = edit_handicap(data.get("Handicap"))
    with right:
        st.subheader("Exact score")
        st.caption("Rows: home goals, columns: away goals. Empty cell = not on offer.")
        exact_score = edit_exact_score(data.get("Exact Score"))

    current = {
        key: value
        for key, value in (
            ("Name", data.get("Name")),  # match details are not edited, just passed on
            ("Date", data.get("Date")),
            ("Outcome", outcome),
            ("Handicap", handicap),
            ("Exact Score", exact_score),
        )
        if value
    }
    file_id = info.get("event_id") or ("example" if selected == EXAMPLE_KEY else "file")
    loaded, edited = MatchOdds.from_dict(data), MatchOdds.from_dict(current)
    changed = [
        label
        for label, attr in (("1X2", "outcome"), ("Handicap", "handicap"), ("Exact score", "exact_score"))
        if getattr(loaded, attr) != getattr(edited, attr)
    ]
    reset_column, clean_column, raw_column = downloads.columns(3)
    reset_column.button(
        "Restore loaded odds",
        on_click=reset_odds,
        icon=":material/restart_alt:",
        width="stretch",
        disabled=not changed,
        help=(
            f"Drops manual edits ({', '.join(changed)}) and returns to the fetched or loaded odds."
            if changed
            else "No manual edits."
        ),
    )
    clean_column.download_button(
        "Download cleaned JSON (loadable)",
        json.dumps(current, ensure_ascii=False, indent=2),
        file_name=f"match_{file_id}.json",
        mime="application/json",
        on_click="ignore",
        icon=":material/download:",
        width="stretch",
        help=(
            "1X2, handicap and exact score odds in the match.json format, including your edits "
            "from the tables below. Load it with MatchOdds.from_json(path)."
        ),
    )
    raw_column.download_button(
        "Download full API JSON",
        # a function: several MB are serialised only after the click
        (lambda: json.dumps(event, ensure_ascii=False, indent=2)) if event else "",
        file_name=f"superbet_{file_id}.json",
        mime="application/json",
        on_click="ignore",
        icon=":material/data_object:",
        width="stretch",
        disabled=event is None,
        help=(
            "The full Superbet response for this match: all markets, statistics and metadata."
            if event
            else "This match has no raw API data (it is the example or a cleaned file from disk)."
        ),
    )

    match = MatchOdds.from_dict(current, event_id=info.get("event_id"), name=info["name"])
    with summary:
        odds_summary(match)

for tab, render in zip(tabs[1:], (overround_tab, result_tab, diff_tab, score_tab, game_tab)):
    with tab:
        try:
            render(match)
        except ValueError as e:
            st.info(f"This cannot be calculated: {e}")
