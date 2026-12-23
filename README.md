# Odds → probabilities

A Streamlit app that turns bookmaker odds for a football match into outcome
probabilities and picks the best score prediction for a prediction game.

It fetches the 1X2, handicap and exact score markets from the Superbet API,
removes the bookmaker's overround and shows:

- the overround of every market,
- 1X2 result probabilities estimated from each market,
- the goal difference distribution,
- the most likely exact scores,
- the prediction with the most expected points, given your game's scoring rules.

## Running

Requires Python 3.11 or newer.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Enter one or more Superbet match IDs in the sidebar and click **Fetch odds**,
or load a saved JSON file. `match.json` is included as an example, so the app
works without a connection.

## Files

| File | Contents |
| --- | --- |
| `streamlit_app.py` | The Streamlit app |
| `match_odds.py` | `MatchOdds`: overround removal (proportional, Shin, power) and all probability calculations |
| `superbet.py` | Fetching matches from the Superbet API and cleaning them into the `match.json` format |
| `match.json` | Example match data |
| `code_test.ipynb` | Notebook the fetching code started from |

`match_odds.py` and `superbet.py` also work on their own:

```bash
python match_odds.py          # analysis of match.json in the terminal
python superbet.py 15308942   # fetch matches by ID
```

## Data format

```json
{
  "Name": "Home – Away",
  "Date": "2027-01-02T17:30:00Z",
  "Outcome": {"1": 2.25, "X": 3.35, "2": 2.82},
  "Exact Score": {"1:0": 9.4, "1:1": 6.6},
  "Handicap": {"-0.5": [2.22, 1.6], "0.5": [1.39, 2.8]}
}
```

Handicap keys are the home team's line; each value is `[home odds, away odds]`.

## Note

Match IDs go out of date once a match is played. Change `DEFAULT_IDS` in
`superbet.py` to a current match to keep the pre-filled ID working.
