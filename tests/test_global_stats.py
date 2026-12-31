"""T001: which uses of a statistic leak the future, and which do not."""

import pytest

from seismic_linter.analyzer import analyze_code

LEAKS = [
    "x = x - x.mean()",
    "y = (x - np.mean(x)) / 2",
    "x -= x.mean()",
    "x /= np.abs(x).max()",
    "o = [v / max(data) for v in data]",
    "y = np.subtract(x, x.mean())",
    "y = x - (x.min() if centre else 0)",
    "y = x - (0 or x.min())",
    "y = x * -x.max()",
    # Written into every row, or used to fill gaps
    "df['b'] = df['a'].mean()",
    "df = df.fillna(df.mean())",
    "n = df.assign(level=df.a.mean())",
    # Thresholds
    "label = np.where(x > np.median(x), 1, 0)",
    # Through variables
    "mu = x.mean()\ny = x - mu",
    "mu: float = x.mean()\ny = x - mu",
    "low, high = x.min(), x.max() + 1\ny = x / high",
    "y = x - (mu := x.mean())\n",
    "v = df['a'].values\nw = df['a'] - v.mean()",
    "v = np.asarray(df['a'])\nw = df['a'] - v.mean()",
    # The whole series normalizes a part of itself
    "train = df[:n]\nz = train - df.mean()",
    "train, test = train_test_split(df, shuffle=False)\nz = train - df.mean()",
    "for v in data:\n    out.append(v - data.mean())",
    "for i, (a, b) in enumerate(data):\n    out.append(a - data.mean())",
    # The tail runs to the end of the series
    "tail = x[n:]\nz = tail - tail.mean()",
    "z = df[::2] - df[::2].mean()",
    # Rolling values against a global one
    "z = df.a.rolling(5).mean() - df.a.mean()",
    "def f(x):\n    return x - x.mean()",
    "g = lambda x: x - x.mean()",
    "import cupy as cp\nz = x - cp.mean(x)",
    (
        "class Scaler:\n"
        "    def fit_transform(self, X):\n"
        "        self.mu = X.mean(axis=0)\n"
        "        return X - self.mu"
    ),
]

HARMLESS = [
    "print(df['x'].mean())",
    "loss = ((p - t) / scale).pow(2).mean()",
    "r2 = 1 - np.sum((y - p) ** 2) / np.sum((y - y.mean()) ** 2)",
    "centred = np.sum((y - y.mean()) ** 2, axis=0)",
    "share = (x > x.mean()).mean()",
    "assert abs(x.mean() - x[0]) < 1",
    "plt.xlim(x.min(), x.max())",
    "bins = np.linspace(x.min(), x.max(), 10)",
    "span = x.max() - x.min()",
    "steps = int((x.max() - x.min()) / dx)",
    "y = x / x.shape[0]",
    "y = x.sum() / x.max()",
    "snr = np.max(signal) / np.std(noise)",
    "day = pd.DatetimeIndex(t).normalize()",
    "y = max(a, b) - a",
    "level = np.mean()\ny = level - x",
    # Training statistics are what the rule asks for
    "test = (test - train.mean()) / train.std()",
    "X_train = X_train - X_train.mean()",
    "t = train_df['a']\nz = test_df['a'] - t.mean()",
    # Time stamps
    "cutoff = df['time'].quantile(0.8)\ntrain = df[df['time'] < cutoff]",
    "age = df.index - df.index.min()",
    "age = origin_time.values - origin_time.values.min()",
    # Windows and parts that stop before the end
    "past = x[:i]\nz = (x[i] - past.mean()) / past.std()",
    "z = x[i] - x[i - n : i].mean()",
    "z = df - df[:n].close.abs().mean()",
    "z = cft - np.max(cft[trace, on:off])",
    "z = df - (df[:n] * 2).mean()",
    "z = df - (-df[:n]).mean()",
    "z = df - df[df.time < cut].mean()",
    "past = df.time < cut\nz = df - df[past].mean()",
    "z = (window - window.mean()) / window.std()",
    "z = df.a - df.a.rolling(9).mean()",
    "z = df.a - df.groupby('s').dropna().a.mean()",
    # Fitting and applying in different calls
    (
        "class Scaler:\n"
        "    def fit(self, X):\n"
        "        self.mu = X.mean()\n"
        "    def transform(self, X):\n"
        "        return X - self.mu"
    ),
    # A variable that no longer holds the statistic
    "mu = x.mean()\nmu = 3\ny = x - mu",
    "mu = x.mean()\ndef f(mu, x):\n    return x - mu",
]


def _t001(source):
    found = analyze_code(source)
    assert all(v.rule_id != "E001" for v in found), found
    return [v for v in found if v.rule_id == "T001"]


@pytest.mark.parametrize("source", LEAKS)
def test_statistic_applied_to_its_own_series_is_reported(source):
    assert _t001(source)


@pytest.mark.parametrize("source", HARMLESS)
def test_other_uses_are_not_reported(source):
    assert _t001(source) == []


def test_points_at_the_statistic_and_reports_it_once():
    found = _t001("mu = x.mean()\na = x - mu\nb = x / mu\n")
    assert [(v.lineno, v.col_offset) for v in found] == [(1, 5)]
    assert "Global mean() of 'x'" in found[0].message


@pytest.mark.parametrize("name", ["wind_speed", "winter", "strain"])
def test_data_names_that_only_resemble_windows_or_training_sets(name):
    assert _t001(f"y = {name} - {name}.mean()")


def test_t002_covers_fit_transform():
    assert [v.rule_id for v in analyze_code("scaler.fit_transform(df)")] == ["T002"]
    assert analyze_code("scaler.fit_transform(X_train)") == []
