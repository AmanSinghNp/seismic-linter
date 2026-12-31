# Detection Rules

## Temporal Causality Rules

### T001: Global Statistics
**Severity**: Warning
**Description**: Reports a statistic (mean, std, var, min, max, median, quantile, percentile) of a whole series that is applied back to the same series: subtracted, divided, compared, written into a column or passed to calls such as `fillna` and `clip`.
**Reasoning**: The statistic contains the future, so every early sample that it touches does too.
**Example**:
```python
# Violation
df['val_norm'] = (df['val'] - df['val'].mean()) / df['val'].std()

# Violation: the threshold for the first sample depends on the last one
trigger = cft > cft.mean() + 3 * cft.std()

# Violation: the training set is scaled with the mean of all data
train = df[:split]
train = train - df.mean()

# Fix: a rolling window
df['val_norm'] = (df['val'] - df['val'].rolling('1h').mean()) / df['val'].rolling('1h').std()

# Fix: statistics of the training split
test = (test - train.mean()) / train.std()

# Suppression
df['val_norm'] = df['val'] - df['val'].mean()  # seismic-linter: ignore T001
```

Statistics are followed through variables (`mu = x.mean()`, then `x - mu`) within one function.

**Not reported**:
- Statistics that never reach the samples: `print(x.mean())`, `plt.xlim(x.min(), x.max())`, `loss = (pred - target).pow(2).mean()`.
- Statistics of a part that stops before the end (`x[:i]`, `df[df.time < cutoff]`), and of `groupby`, `rolling`, `expanding`, `resample` and `ewm`.
- Time stamps, such as a cut-off `df['time'].quantile(0.8)` or `t - t.min()`.
- Variables whose name says they are a training set or a window, such as `X_train`, `train_df`, `window`, `segment` and `batch`.

**Limitations**: Statistics that pass through another function or a dictionary are not followed. Removing the mean of a trace before a filter is reported as well. Suppress it if no forecast is made from that trace.

### T002: Premature Fitting
**Severity**: Info
**Description**: Warns about `fit()` and `fit_transform()` called on likely non-training data (e.g., raw `df`, `data`, `X`).
**Reasoning**: Fitting a scaler or model on the entire dataset before splitting leaks distributional information from the test set.
**Example**:
```python
# Violation
scaler.fit(df) 
X_train, X_test = train_test_split(df, shuffle=False)

# Fix
X_train, X_test = train_test_split(df, shuffle=False)
scaler.fit(X_train)
```

### T003: Random Splitting
**Severity**: Error
**Description**: Detects `train_test_split` without explicitly setting `shuffle=False`.
**Reasoning**: Random shuffling destroys temporal order, allowing the model to train on future data relative to some test points.
**Example**:
```python
# Violation
train, test = train_test_split(df) 
# Violation
train, test = train_test_split(df, shuffle=True)

# Fix
train, test = train_test_split(df, shuffle=False)
```

Only literal `shuffle=False` is recognized; variables (e.g. `shuffle=my_flag`) are still reported.
