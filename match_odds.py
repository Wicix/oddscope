"""Match outcome probabilities from bookmaker odds (data in the match.json format).

The MatchOdds class holds three dictionaries of odds:

    outcome      {"1": 2.05, "X": 3.75, "2": 3.4}
    handicap     {-0.5: (2.0, 1.78), ...}   home line -> (home odds, away odds)
    exact_score  {(1, 0): 8.7, ...}         (home goals, away goals) -> odds

Each method uses one of them:

    overround           overround_outcome, overround_handicap, overround_exact_score, overrounds
    1X2 result       result_from_outcome, result_from_handicap, result_from_exact_score
    goal difference  goal_diff_from_handicap, goal_diff_from_exact_score
    exact score      exact_score_from_exact_score
    prediction game  points_distribution, expected_points, evaluate_prediction,
                     predictions_table, best_prediction, best_predictions

The prediction game uses the exact score market for the exact score; the chances
of the 1X2 result and the goal difference come from the markets chosen in the
sources dict, e.g. {"result": "outcome", "goal_diff": "handicap"} (by default
the exact score market for the result and the handicap for the goal difference). Points are given as a dict,
e.g. {"result": 1, "goal_diff": 3, "exact": 5}: a prediction earns the highest
matching reward (with cumulative=True the rewards add up). A prediction is
chosen by one of the criteria:

    expected_points   most points on average (expected value)
    p_result          highest chance of hitting the 1X2 result
    p_goal_diff       highest chance of hitting the goal difference
    p_exact           highest chance of hitting the exact score

Ties within a criterion are broken by the expected value.

Example:

    match = MatchOdds.from_json("match.json")
    match.overrounds()
    match.result_from_handicap(method="power")
    match.best_prediction({"result": 1, "goal_diff": 3, "exact": 5})
"""
import json
import math

METHODS = ("proportional", "shin", "power")
DEFAULT_POINTS = {"result": 1, "goal_diff": 3, "exact": 5}
CRITERIA = ("expected_points", "p_result", "p_goal_diff", "p_exact")
# prediction game: markets that can give the chance of hitting the result / goal difference
SOURCES = {"result": ("exact_score", "outcome", "handicap"), "goal_diff": ("exact_score", "handicap")}
DEFAULT_SOURCES = {"result": "exact_score", "goal_diff": "handicap"}


class MatchOdds:
    """Odds for one match: 1X2, handicap and exact score.   

    D is the goal difference: home goals - away goals.
    A handicap with line h wins for the home side when D + h > 0, i.e. D >= 0.5 - h.
    E.g. line -1.5 is the bet "home team wins by at least two goals" (D >= 2).
    """

    def __init__(self, outcome=None, handicap=None, exact_score=None, event_id=None, name=None):
        self.outcome = outcome
        self.handicap = handicap
        self.exact_score = exact_score
        self.event_id = event_id
        self.name = name

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    @classmethod
    def from_dict(cls, data, event_id=None, name=None):
        """Dict in the match.json format: {"Outcome": ..., "Handicap": ..., "Exact Score": ...}."""
        outcome = data.get("Outcome")
        handicap = data.get("Handicap")
        exact_score = data.get("Exact Score")

        if outcome is not None:
            outcome = {key: float(price) for key, price in outcome.items()}
        if handicap is not None:
            handicap = {
                float(line): (float(home), float(away))
                for line, (home, away) in handicap.items()
            }
            handicap = dict(sorted(handicap.items()))
        if exact_score is not None:
            exact_score = {
                cls._parse_score(score): float(price) for score, price in exact_score.items()
            }
        return cls(outcome, handicap, exact_score, event_id, name)

    @classmethod
    def from_json(cls, path, event_id=None, name=None):
        """Loads a file in the match.json format."""
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f), event_id, name)

    @staticmethod
    def _parse_score(score):
        """'2:1' or (2, 1) -> (2, 1)."""
        if isinstance(score, str):
            home, away = score.split(":")
        else:
            home, away = score
        return int(home), int(away)

    def _need(self, market):
        """Returns the market's dict, or raises an error if the market is missing."""
        data = getattr(self, market)
        if not data:
            raise ValueError(f"The match data has no '{market}' market.")
        return data

    # ------------------------------------------------------------------
    # Removing the overround
    # ------------------------------------------------------------------

    @staticmethod
    def _bisect(f, lo, hi, steps=200):
        """Root of a decreasing function f with f(lo) > 0 > f(hi)."""
        for _ in range(steps):
            mid = (lo + hi) / 2
            if f(mid) > 0:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    @staticmethod
    def remove_overround(odds, method="shin"):
        """Turns a list of odds into probabilities that sum to 1.

        The starting point is q_i = 1 / odds_i; their sum B exceeds 1 by the overround.
        - proportional: p_i = q_i / B
        - shin:         Shin's model (the overround as protection against insider bettors);
                        cuts long odds harder than the proportional method
        - power:        p_i = q_i ** k, with k chosen so that the sum equals 1
        """
        if method not in METHODS:
            raise ValueError(f"Unknown method '{method}'. Available: {', '.join(METHODS)}")
        if any(price <= 1 for price in odds):
            raise ValueError(f"Odds must be greater than 1: {list(odds)}")

        implied = [1 / price for price in odds]
        booksum = sum(implied)

        if method == "shin" and booksum > 1:  # without an overround Shin's model has no solution

            def shin(z):
                return [
                    (math.sqrt(z * z + 4 * (1 - z) * q * q / booksum) - z) / (2 * (1 - z))
                    for q in implied
                ]

            probs = shin(MatchOdds._bisect(lambda z: sum(shin(z)) - 1, 0.0, 1 - 1e-9))
        elif method == "power":

            def power(k):
                return [q**k for q in implied]

            probs = power(MatchOdds._bisect(lambda k: sum(power(k)) - 1, 1e-6, 1e3))
        else:
            probs = implied

        total = sum(probs)
        return [p / total for p in probs]

    # ------------------------------------------------------------------
    # Overround (sum of 1/odds - 1)
    # ------------------------------------------------------------------

    @staticmethod
    def _overround(odds):
        return sum(1 / price for price in odds) - 1

    def overround_outcome(self):
        """Overround of the 1X2 market."""
        return self._overround(self._need("outcome").values())

    def overround_handicap(self):
        """Overround of every handicap line: {line: overround}."""
        return {line: self._overround(pair) for line, pair in self._need("handicap").items()}

    def overround_exact_score(self):
        """Overround of the exact score market.

        The offer does not list every score (e.g. 8:0), so this overround covers
        only the listed scores.
        """
        return self._overround(self._need("exact_score").values())

    def overrounds(self):
        """Overrounds of the single-market bets: 1X2 and exact score.

        Handicap is left out on purpose: every line is a separate two-way bet,
        so there is no single handicap overround. Use overround_handicap() for the
        overround of each line.
        """
        result = {}
        if self.outcome:
            result["1X2"] = self.overround_outcome()
        if self.exact_score:
            result["Exact score"] = self.overround_exact_score()
        return result

    # ------------------------------------------------------------------
    # 1X2 result
    # ------------------------------------------------------------------

    def result_from_outcome(self, method="shin"):
        """1X2 from the 1X2 market."""
        odds = self._need("outcome")
        probs = self.remove_overround([odds["1"], odds["X"], odds["2"]], method)
        return dict(zip(("1", "X", "2"), probs))

    def result_from_handicap(self, method="shin"):
        """1X2 from the handicap: P(1) = P(D >= 1) from line -0.5, P(2) = 1 - P(D >= 0) from line +0.5."""
        at_least = self._handicap_at_least(method)
        if 0 not in at_least or 1 not in at_least:
            raise ValueError("The 1X2 result needs the handicap lines -0.5 and +0.5.")
        return {"1": at_least[1], "X": at_least[0] - at_least[1], "2": 1 - at_least[0]}

    def result_from_exact_score(self, method="shin"):
        """1X2 from the exact score: summed probabilities of home wins, draws and away wins."""
        result = {"1": 0.0, "X": 0.0, "2": 0.0}
        for score, p in self._exact_score_probs(method).items():
            result[self._result(score)] += p
        return result

    @staticmethod
    def _result(score):
        """(2, 1) -> "1", (1, 1) -> "X", (0, 2) -> "2"."""
        home, away = score
        return "1" if home > away else "X" if home == away else "2"

    # ------------------------------------------------------------------
    # Goal difference
    # ------------------------------------------------------------------

    def _handicap_at_least(self, method):
        """{k: P(D >= k)} from each handicap line on its own, sorted by k.

        Assumes half lines (-0.5, 1.5, ...) and consistent probabilities.
        """
        at_least = {
            round(0.5 - line): self.remove_overround([home, away], method)[0]
            for line, (home, away) in self._need("handicap").items()
        }
        return dict(sorted(at_least.items()))

    def goal_diff_from_handicap(self, method="shin"):
        """Goal difference from the handicap: {"<=-3": p, "-2": p, ..., "3": p, ">=4": p}.

        The outer buckets follow from the most extreme lines on offer.
        """
        at_least = self._handicap_at_least(method)
        ks = list(at_least)
        probs = {f"<={ks[0] - 1}": 1 - at_least[ks[0]]}
        for k, next_k in zip(ks, ks[1:]):
            label = str(k) if next_k == k + 1 else f"{k}..{next_k - 1}"  # gap between lines
            probs[label] = at_least[k] - at_least[next_k]
        probs[f">={ks[-1]}"] = at_least[ks[-1]]
        return probs

    def goal_diff_from_exact_score(self, method="shin", low=None, high=None):
        """Goal difference from the exact score: {"-2": p, "-1": p, "0": p, ...}.

        low and high merge the extreme differences into "<=low" and ">=high"; e.g.
        low=-3, high=4 gives the same buckets as goal_diff_from_handicap for lines -3.5 ... 2.5.
        """
        by_diff = {}
        for (home, away), p in self._exact_score_probs(method).items():
            by_diff[home - away] = by_diff.get(home - away, 0.0) + p

        probs = {}
        if low is not None:
            probs[f"<={low}"] = sum(p for d, p in by_diff.items() if d <= low)
        for d in sorted(by_diff):
            if (low is None or d > low) and (high is None or d < high):
                probs[str(d)] = by_diff[d]
        if high is not None:
            probs[f">={high}"] = sum(p for d, p in by_diff.items() if d >= high)
        return probs

    # ------------------------------------------------------------------
    # Exact score
    # ------------------------------------------------------------------

    def _exact_score_probs(self, method):
        """{(home goals, away goals): p} after removing the overround."""
        odds = self._need("exact_score")
        return dict(zip(odds, self.remove_overround(list(odds.values()), method)))

    def exact_score_from_exact_score(self, method="shin"):
        """Exact score from the exact score market: {"2:1": p, ...}."""
        return {f"{h}:{a}": p for (h, a), p in self._exact_score_probs(method).items()}

    # ------------------------------------------------------------------
    # Prediction game: points for the right result, goal difference and exact score
    # ------------------------------------------------------------------

    @staticmethod
    def _points_rules(points):
        """Points dict; missing keys take their value from DEFAULT_POINTS."""
        if points is None:
            return dict(DEFAULT_POINTS)
        unknown = [key for key in points if key not in DEFAULT_POINTS]
        if unknown:
            raise ValueError(
                f"Unknown points keys: {', '.join(unknown)}. Available: {', '.join(DEFAULT_POINTS)}"
            )
        return {**DEFAULT_POINTS, **points}

    @staticmethod
    def _sources_rules(sources):
        """Sources dict; missing keys take their value from DEFAULT_SOURCES."""
        sources = {**DEFAULT_SOURCES, **(sources or {})}
        for key, source in sources.items():
            if source not in SOURCES.get(key, ()):
                raise ValueError(f"Unknown source {key}={source!r}. Available: {SOURCES}")
        return sources

    def _market_probs(self, method, sources):
        """Probabilities from the markets chosen by `sources`:

        result: {"1": p, "X": p, "2": p}
        diffs:  {d: P(D = d)} for the differences the handicap prices on its own
                (k and k + 1 both on offer); empty for the exact score market.
        """
        sources = self._sources_rules(sources)
        result = {
            "exact_score": lambda: self.result_from_exact_score(method),
            "outcome": lambda: self.result_from_outcome(method),
            "handicap": lambda: self.result_from_handicap(method),
        }[sources["result"]]()
        diffs = {}
        if sources["goal_diff"] == "handicap":
            at_least = self._handicap_at_least(method)
            diffs = {k: at_least[k] - at_least[k + 1] for k in at_least if k + 1 in at_least}
        return result, diffs

    def _evaluate(self, prediction, probs, result, diffs, points, cumulative):
        """Expected points, points distribution and hit chances of a prediction.

        probs:  {(home, away): p} from the exact score market (exact score),
        result: {"1": p, "X": p, "2": p} from the chosen market (1X2 result),
        diffs:  {d: P(D = d)} from the chosen market (goal difference); a difference
                missing here (e.g. 5 when the handicap ends at ">=4") comes from `probs`.
        Hitting the score means hitting the difference, which means hitting the result,
        so there are four outcomes: exact score, difference only, result only, nothing.
        """
        diff = prediction[0] - prediction[1]
        p_exact = probs.get(prediction, 0.0)
        if diff in diffs:
            p_goal_diff = diffs[diff]
        else:
            p_goal_diff = sum(p for score, p in probs.items() if score[0] - score[1] == diff)
        # when the markets disagree, keep exact score <= difference <= result:
        # the right score always gives the right difference, and that the right result
        p_goal_diff = max(p_goal_diff, p_exact)
        p_result = max(result[self._result(prediction)], p_goal_diff)

        points = self._points_rules(points)
        r, g, e = points["result"], points["goal_diff"], points["exact"]
        rewards = (r, r + g, r + g + e) if cumulative else (r, max(r, g), max(r, g, e))
        distribution = {}
        for earned, p in (
            (0, 1 - p_result),
            (rewards[0], p_result - p_goal_diff),
            (rewards[1], p_goal_diff - p_exact),
            (rewards[2], p_exact),
        ):
            if p > 1e-12:
                distribution[earned] = distribution.get(earned, 0.0) + p
        return {
            "prediction": f"{prediction[0]}:{prediction[1]}",
            "expected_points": sum(earned * p for earned, p in distribution.items()),
            "p_result": p_result,
            "p_goal_diff": p_goal_diff,
            "p_exact": p_exact,
            "distribution": dict(sorted(distribution.items())),
        }

    def evaluate_prediction(
        self, prediction, points=None, method="shin", cumulative=False, sources=None
    ):
        """Expected points, the chances of hitting the result, goal difference and exact score,
        and the points distribution {0: p, 1: p, 3: p, 5: p}.

        sources: markets for the chances, e.g. {"result": "outcome", "goal_diff": "handicap"};
            result     "exact_score", "outcome" or "handicap"
            goal_diff  "exact_score" or "handicap"
        The exact score always comes from the exact score market.
        """
        probs = self._exact_score_probs(method)
        result, diffs = self._market_probs(method, sources)
        return self._evaluate(self._parse_score(prediction), probs, result, diffs, points, cumulative)

    def points_distribution(self, prediction, points=None, method="shin", cumulative=False, sources=None):
        """Distribution of the points a prediction earns: {0: p, 1: p, 3: p, 5: p}."""
        row = self.evaluate_prediction(prediction, points, method, cumulative, sources)
        return row["distribution"]

    def expected_points(self, prediction, points=None, method="shin", cumulative=False, sources=None):
        """Expected points for a prediction."""
        row = self.evaluate_prediction(prediction, points, method, cumulative, sources)
        return row["expected_points"]

    def predictions_table(
        self, points=None, method="shin", cumulative=False, sort_by="expected_points", sources=None
    ):
        """Every score on offer evaluated as a prediction, sorted descending by `sort_by`."""
        if sort_by not in CRITERIA:
            raise ValueError(f"Unknown criterion '{sort_by}'. Available: {', '.join(CRITERIA)}")
        probs = self._exact_score_probs(method)  # computed once for the whole table
        result, diffs = self._market_probs(method, sources)
        rows = [self._evaluate(score, probs, result, diffs, points, cumulative) for score in probs]
        return sorted(rows, key=lambda row: (row[sort_by], row["expected_points"]), reverse=True)

    def best_prediction(
        self, points=None, method="shin", cumulative=False, criterion="expected_points", sources=None
    ):
        """Best prediction by a criterion (ties broken by the expected value)."""
        return self.predictions_table(points, method, cumulative, criterion, sources)[0]

    def best_predictions(self, points=None, method="shin", cumulative=False, sources=None):
        """Best prediction for every criterion: {criterion: evaluated prediction}."""
        rows = self.predictions_table(points, method, cumulative, "expected_points", sources)
        return {
            criterion: max(rows, key=lambda row: (row[criterion], row["expected_points"]))
            for criterion in CRITERIA
        }

    def __repr__(self):
        markets = [
            label
            for label, data in (
                ("1X2", self.outcome),
                ("Handicap", self.handicap),
                ("Exact score", self.exact_score),
            )
            if data
        ]
        return f"MatchOdds({self.name or self.event_id or 'match'}: {', '.join(markets)})"


if __name__ == "__main__":
    match = MatchOdds.from_json("match.json")
    print(match)

    print("\nOverround:")
    for market, value in match.overrounds().items():
        print(f"  {market:<20} {value:6.2%}")
    for line, value in match.overround_handicap().items():
        print(f"    line {line:+.1f}          {value:6.2%}")

    for method in METHODS:
        print(f"\n1X2 result, {method} method:")
        print(f"  {'source':<16}{'1':>7}{'X':>7}{'2':>7}")
        for source, probs in (
            ("1X2", match.result_from_outcome(method)),
            ("handicap", match.result_from_handicap(method)),
            ("exact score", match.result_from_exact_score(method)),
        ):
            print(f"  {source:<16}" + "".join(f"{probs[r]:7.1%}" for r in ("1", "X", "2")))

    lines = list(match.handicap)
    low, high = round(-0.5 - max(lines)), round(0.5 - min(lines))
    from_handicap = match.goal_diff_from_handicap()
    from_scores = match.goal_diff_from_exact_score(low=low, high=high)
    print("\nGoal difference (home - away), shin method:")
    print(f"  {'D':>5}{'handicap':>10}{'exact score':>13}")
    for label, p in from_handicap.items():
        print(f"  {label:>5}{p:10.1%}{from_scores.get(label, 0.0):13.1%}")

    print("\nMost likely scores, shin method:")
    scores = match.exact_score_from_exact_score()
    for score, p in sorted(scores.items(), key=lambda item: item[1], reverse=True)[:8]:
        print(f"  {score:>5} {p:6.1%}   fair odds {1 / p:6.2f}")

    points = {"result": 1, "goal_diff": 3, "exact": 5}
    labels = {
        "expected_points": "most points on average",
        "p_result": "best chance: result",
        "p_goal_diff": "best chance: difference",
        "p_exact": "best chance: score",
    }
    print(f"\nPrediction game {points}, shin method:")
    print(f"  {'criterion':<24}{'pick':>5}{'E[pts]':>9}{'result':>10}{'diff':>9}{'score':>8}")
    for criterion, row in match.best_predictions(points).items():
        print(
            f"  {labels[criterion]:<24}{row['prediction']:>5}{row['expected_points']:9.3f}"
            f"{row['p_result']:10.1%}{row['p_goal_diff']:9.1%}{row['p_exact']:8.1%}"
        )

    best = match.best_prediction(points)
    print(f"\nPoints distribution for {best['prediction']}:")
    for earned, p in match.points_distribution(best["prediction"], points).items():
        print(f"  {earned} pts: {p:6.1%}")

    print("\nBest prediction (expected value) by the sources of the result and goal difference:")
    for result_source in SOURCES["result"]:
        for diff_source in SOURCES["goal_diff"]:
            sources = {"result": result_source, "goal_diff": diff_source}
            row = match.best_prediction(points, sources=sources)
            print(
                f"  result {result_source:<12} difference {diff_source:<12}"
                f"{row['prediction']}  E[pts] = {row['expected_points']:.3f}"
            )

    print("\nBest prediction (expected value) by overround removal method:")
    for method in METHODS:
        row = match.best_prediction(points, method)
        print(f"  {method:<13} {row['prediction']}  E[pts] = {row['expected_points']:.3f}")
