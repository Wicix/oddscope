"""Fetching matches from the Superbet API (based on code_test.ipynb).

One match:
    event = fetch_event_superbet(16299757)
    data = clean_event_data_superbet(event)       # match.json format
    match = MatchOdds.from_dict(data)

Many matches, iterating over IDs:
    for event_id, data, info, event, error in iter_matches(parse_event_ids("16299756, 16299757")):
        ...
"""
import json

import requests

API_URL = "https://production-superbet-offer-pl.freetls.fastly.net/v3/subscription/pl-PL/events"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# our key -> market name in the Polish Superbet API (must stay in Polish)
names_mapping = {
    "Outcome": "Mecz",
    "Handicap": "Handicap",
    "Exact Score": "Dokładny wynik",
}

MAX_IDS = 100  # how many IDs can be checked in one go
# match pre-filled in the app and used by `python superbet.py` without arguments;
# replace it with a current one when the match has been played
DEFAULT_IDS = "15308942"


# ----------------------------------------------------------------------
# API communication and data cleaning (as in code_test.ipynb)
# ----------------------------------------------------------------------

def fetch_event_superbet(event_id, timeout=(5, 30)):
    """Fetches the data of one match."""
    with requests.get(
        API_URL,
        params={"events": event_id},
        headers=HEADERS,
        stream=True,
        timeout=timeout,  # (connect, read gap)
    ) as response:
        if response.status_code in (400, 404):
            raise ValueError(f"Superbet does not recognise match ID {event_id}.")
        response.raise_for_status()  # error on e.g. 500
        for line in response.iter_lines():
            if line.startswith(b"data:"):
                events = json.loads(line.removeprefix(b"data:"))
                if not events:
                    raise ValueError(f"Superbet has no match with ID {event_id}.")
                return events[0]
    raise ValueError(f"No data for event {event_id}.")


def find_indexes_superbet(event, name_dict=names_mapping):
    """Positions of the wanted markets in the event["markets"] list."""
    inverse_mapping = {v: k for k, v in name_dict.items()}
    indexes_dict = {}
    for i, market in enumerate(event.get("markets", [])):
        if market["name"] in name_dict.values():
            indexes_dict[inverse_mapping[market["name"]]] = i
    if len(indexes_dict) != len(name_dict):
        missing_markets = [key for key in name_dict if key not in indexes_dict]
        raise ValueError(f"Missing markets: {', '.join(missing_markets)}.")
    return indexes_dict


def handicap_line_from_name(name):
    """'Wisła Płock (-1.5)' -> -1.5"""
    return float(name.rpartition("(")[2].rstrip(")"))


def handicap_to_dict_superbet(raw):
    """Handicap odds {name: odds} -> {home line: (home odds, away odds)}.

    The odds come in pairs: home, away. If a pair does not match
    (the away line is not minus the home line), raises ValueError instead
    of silently pairing the wrong odds.
    """
    items = list(raw.items())
    result = {}
    for (key_home, odds_home), (key_away, odds_away) in zip(items[::2], items[1::2]):
        line = handicap_line_from_name(key_home)
        if handicap_line_from_name(key_away) != -line:
            raise ValueError(f"Handicap: odds '{key_home}' and '{key_away}' are not a pair.")
        result[line] = (float(odds_home), float(odds_away))
    return dict(sorted(result.items()))


def clean_event_data_superbet(event_data):
    """Raw match -> dict in the match.json format, with the match details first.

        {"Name": "Home – Away", "Date": "2026-12-17T19:00:00Z",
         "Outcome": {...}, "Exact Score": {...}, "Handicap": {...}}

    MatchOdds.from_dict reads only the three odds keys, so the other keys do not get in the way.
    """
    if not event_data.get("markets"):
        raise ValueError("No odds on offer (the match is finished or not on offer).")
    indexes = find_indexes_superbet(event_data, names_mapping)
    clean_dict = {"Name": get_name(event_data), "Date": get_date(event_data)}
    for key, position in indexes.items():
        odds = event_data["markets"][position]["odds"]
        clean_dict[key] = {odd["metadata"]["name"]: odd["price"] for odd in odds}
        if key == "Handicap":
            clean_dict[key] = handicap_to_dict_superbet(clean_dict[key])
    return clean_dict


# ----------------------------------------------------------------------
# Match details and iterating over IDs
# ----------------------------------------------------------------------

def get_name(event):
    """"Home·Away" from the API -> "Home – Away"."""
    return event["fixture"]["event_name"].replace("·", " – ")


def get_date(event):
    """Kick-off time in UTC, e.g. "2026-12-17T19:00:00Z"."""
    return event["fixture"]["utc_date"]


def details_to_info(details, event_id=None):
    """Dict with "Name" and "Date" -> the info dict shown by the app (name, start)."""
    date = details.get("Date")
    return {
        "event_id": str(event_id) if event_id else None,
        "name": details.get("Name") or f"Match {event_id}",
        "start": date.replace("T", " ").removesuffix("Z")[:16] if date else None,
    }


def event_info(event, event_id):
    """Name and kick-off time (UTC) of the match."""
    details = {"Name": get_name(event), "Date": get_date(event)}
    return details_to_info(details, event_id)


def parse_event_ids(text):
    """List of numeric match IDs from the entered text.

    IDs are separated by whitespace (spaces, tabs, new lines) or commas:
        "16299756, 16299757\\n16299758" -> ["16299756", "16299757", "16299758"]
    Every ID must be made of digits 0-9 only; otherwise raises ValueError
    listing all the wrong entries.
    """
    tokens = text.replace(",", " ").split()
    wrong = [token for token in tokens if not (token.isascii() and token.isdigit())]
    if wrong:
        listed = ", ".join(f"'{token}'" for token in wrong[:5])
        more = f" and {len(wrong) - 5} more" if len(wrong) > 5 else ""
        raise ValueError(f"A match ID must contain digits only. Invalid: {listed}{more}.")

    event_ids = list(dict.fromkeys(tokens))  # no duplicates, same order
    if not event_ids:
        raise ValueError(f"Enter at least one match ID, e.g. {DEFAULT_IDS.split()[0]}.")
    if len(event_ids) > MAX_IDS:
        raise ValueError(f"Too many IDs ({len(event_ids)}); at most {MAX_IDS} at once.")
    return event_ids


def iter_matches(event_ids):
    """Iterates over the IDs and fetches each match in turn.

    Yields (event_id, data, info, event, error) for every ID:
    data is the odds in the match.json format, info is name/kick-off,
    and event is the whole raw API response. On success error is None;
    when a match cannot be loaded, data, info and event are None and error
    gives the reason. One bad ID does not stop the loop.
    """
    for event_id in event_ids:
        try:
            event = fetch_event_superbet(event_id)
            data = clean_event_data_superbet(event)
        except requests.RequestException as e:
            yield event_id, None, None, None, f"Connection error: {e}"
        except ValueError as e:
            yield event_id, None, None, None, str(e)
        except KeyError as e:
            yield event_id, None, None, None, f"Unexpected data format (missing field {e})."
        else:
            yield event_id, data, event_info(event, event_id), event, None


if __name__ == "__main__":
    import sys

    text = " ".join(sys.argv[1:]) or DEFAULT_IDS
    for event_id, data, info, event, error in iter_matches(parse_event_ids(text)):
        if error:
            print(f"{event_id}: skipped – {error}")
        else:
            sizes = ", ".join(f"{market}: {len(odds)}" for market, odds in data.items() if market in names_mapping)
            print(f"{event_id}: {data['Name']} ({data['Date']}) – {sizes}")
