# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security
- `--output github` escapes file names and messages. A file name with a line break could write its own GitHub Actions workflow command.

### Changed
- **T001**: A statistic is reported only where it is applied back to the series it came from, directly or through variables, as in `x - x.mean()`. Before, every call named `mean`, `std`, `var`, `min`, `max` or `normalize` was reported unless it was windowed, including printed values, plot limits, losses and `DatetimeIndex.normalize()`. On the ObsPy source this takes T001 from 261 findings to 56.
- **T001**: Also covers `median`, `quantile`, `percentile` and their NumPy variants, and training data scaled with statistics of all data.
- **T002**: Also covers `fit_transform()`.
- `--ignore` and `--fail-on` reject values that are not rule IDs, and accept commas. Before, `seismic-linter --ignore T001 src` read `src` as a rule and scanned the current directory instead.
- Ruff is no longer installed with the package. It was only used for development.

### Fixed
- `--output json` prints `[]` when there is nothing to analyze, instead of text.
- The linter runs on projects it cannot write to, on Windows consoles that cannot show its icons, on machines with more than 61 cores under Windows, and on systems where MD5 is restricted.
- `.seismic_cache` no longer shows up in `git status`.
- **Encoding**: Python files saved with a UTF-8 byte order mark are no longer reported as E001 syntax errors.
- **Exclude Patterns**: Default excludes (e.g. `build`, `venv`) match only path segments below the scanned directory, so a project stored under such a directory is no longer skipped silently.
- **Notebooks**: IPython line magics and shell escapes, including backslash-continued ones, no longer make the whole notebook fail with E001. A `%name` continuation line inside brackets is Python, not a magic. Cells with a non-Python cell magic (`%%bash`) are skipped, while `%%time`, `%%timeit`, `%%capture` and `%%prun` keep their Python body and `%time x = expr` keeps its statement. Timing magics also keep their statement after options written compactly or with string and path values, such as `%timeit -n10 -r3 f()` and `%prun -s cumulative f()`.
- **T002**: Unsafe names are matched by word, so names such as `small` or `call_features` no longer trigger. Unsafe markers attached to a data name, such as `Xtest`, `ytest` or `dftest`, still trigger.
- **Suppressions**: Free-text after a second `#` in a suppression comment is not read as rule IDs.
- **Pre-commit**: Added `.pre-commit-hooks.yaml` so the documented `seismic-linter` hook resolves.
- **Runtime**: `verify_monotonicity` accepts empty DataFrames with a time column, as its docstring says, instead of raising that the time column is all NaN.
- **Cache**: Cached results are keyed on the analyzer and rule code as well as the file content, so upgrading the linter no longer reuses findings from the previous rules. Deleting `.seismic_cache` after an upgrade is no longer needed.
- **Coverage gate**: The 90% gate compares unrounded totals and the test suite no longer depends on `.seismic_cache` state.
- **Packaging**: The license is declared as an SPDX expression, which removes the setuptools deprecation warnings from `python -m build`.

### Documentation
- README runtime examples use `time_col` and run as written; sample CLI output matches the tool.

## [0.2.0] - 2026-02-01

### Added
- **Notebook Support**: Full parsing and analysis support for Jupyter Notebooks (`.ipynb`), including pre-commit hooks.
- **Config Management**: Improved configuration handling with `pyproject.toml`, additive merging for exclude/ignore lists.
- **Runtime Validation**: Robust `validate_split_integrity` and `verify_monotonicity` runtime hooks.
- **Testing Helpers**: Helpers for verifying checks in pytest.
- **CLI**: Parallel processing using Manager-Worker pattern.
- **Inline Suppressions**: Support for `# seismic-linter: ignore T001` (same-line only).

### Fixed
- **Exclude Patterns**: Default excludes (e.g., `.git`) now correctly match directory segments without wildcards.
- **Split Integrity**: `validate_split_integrity` now explicitly rejects empty DataFrames.
- **T002 Logic**: Refined `fit()` leakage detection heuristics to reduce false positives.
- **GitHub Action**: Fixed `fail_on_error` input not being passed to Docker container.
- **Circular Imports**: Resolved dependency cycle in internal modules.
- **Validation**: Fixed config validation for list types.

### Changed
- **Architecture**: Unified analysis logic between CLI and internal analyzer to ensure cache consistency.
- **AST**: Migrated from deprecated `ast.NameConstant` to `ast.Constant`.

## [0.1.0] - Initial Release

[Unreleased]: https://github.com/AmanSinghNp/seismic-linter/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/AmanSinghNp/seismic-linter/releases/tag/v0.2.0
[0.1.0]: https://github.com/AmanSinghNp/seismic-linter/releases/tag/v0.1.0
