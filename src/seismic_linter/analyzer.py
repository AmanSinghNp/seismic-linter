"""
Core AST analyzer for detecting temporal leakage patterns.
"""

import ast
import tokenize
import io
import re
from typing import List, Dict, Optional, Tuple, Set
from pathlib import Path
from .global_stats import find_global_statistics
from .rules import Violation, RULES
from .notebook_handler import parse_notebook, NotebookMapper, map_violations
from .caching import ContentCache

# T002 Heuristics
UNSAFE_EXACT_NAMES = {"df", "data", "x", "input", "inputs", "dataframe", "dataset"}
UNSAFE_SUBSTRING_NAMES = ["test", "val", "full", "all", "whole", "entire"]
SAFE_SUBSTRING_NAMES = ["train", "trn", "training", "fit", "sample", "resampled"]


# T002: data names that can carry an unsafe marker with no separator, as in Xtest
DATA_PREFIXES = ("", "x", "y", "df", "data", "dataset", "dataframe")


def _has_unsafe_word(name_lower: str) -> bool:
    """
    True if a word in a snake_case name starts with an unsafe marker, optionally
    after a data name, as in Xtest. Matching words rather than raw substrings keeps
    names such as "small" or "call" from matching "all".
    """
    words = re.split(r"[^a-z0-9]+", name_lower)
    return any(
        word.startswith(prefix + marker)
        for word in words
        for prefix in DATA_PREFIXES
        for marker in UNSAFE_SUBSTRING_NAMES
    )


def extract_suppressions(source: str) -> Dict[int, Set[str]]:
    """
    Parse source code to find suppression comments.
    Format: # seismic-linter: ignore T001 T002
    Returns: Dict[lineno, Set[rule_ids]]

    If tokenization fails (e.g. syntax error or encoding issue), returns empty dict
    (no suppressions applied).
    """
    suppressions: Dict[int, Set[str]] = {}
    try:
        # tokenize.tokenize requires bytes
        tokens = tokenize.tokenize(io.BytesIO(source.encode("utf-8")).readline)
        for token in tokens:
            if token.type == tokenize.COMMENT:
                content = token.string.strip()
                # Match: # seismic-linter: ignore Txxx ...
                match = re.search(r"seismic-linter:\s*ignore\s+(.+)$", content)
                if match:
                    # Anything after a second '#' is a free-text note, not rule IDs
                    rules_str = match.group(1).split("#", 1)[0]
                    # Split by space/comma
                    rules = set(
                        r.strip() for r in re.split(r"[,\s]+", rules_str) if r.strip()
                    )
                    if rules:
                        if token.start[0] not in suppressions:
                            suppressions[token.start[0]] = set()
                        suppressions[token.start[0]].update(rules)
    except tokenize.TokenError:
        pass  # If tokenization fails (syntax error), we just won't suppress anything
    return suppressions


class TemporalAnalyzer(ast.NodeVisitor):
    """AST visitor that detects temporal leakage patterns."""

    def __init__(self, filename: str):
        self.filename = filename
        self.violations: List[Violation] = []
        self.imported_names: Dict[str, str] = {}  # alias -> original_name

    def visit_Module(self, node: ast.Module) -> None:
        """Report statistics applied back to their own series (T001)."""
        rule = RULES["T001"]
        for stat in find_global_statistics(node):
            series = min(stat.data)
            self.violations.append(
                Violation(
                    rule_id=rule.id,
                    message=(
                        f"Global {stat.name}() of '{series}' is applied back to it, "
                        "so early samples depend on later ones. Use a rolling window "
                        "or statistics of the training split."
                    ),
                    filename=self.filename,
                    lineno=stat.node.lineno,
                    col_offset=stat.node.col_offset,
                    severity=rule.severity,
                    context=f"{stat.name}() covers the whole series",
                )
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Track imports to identify relevant functions."""
        if node.module == "sklearn.model_selection":
            for alias in node.names:
                if alias.name == "train_test_split":
                    asname = alias.asname or alias.name
                    self.imported_names[asname] = "train_test_split"
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        """Inspect function calls for leakage patterns."""
        func_name = self._get_func_name(node.func)

        # Detect sklearn operations (T003)
        is_tracked_tts = (
            func_name in self.imported_names
            and self.imported_names[func_name] == "train_test_split"
        )
        is_direct_tts = func_name == "train_test_split"

        if is_tracked_tts or is_direct_tts:
            self._check_train_test_split(node)

        # Detect T002: fitting on potentially leaky data
        if func_name in ("fit", "fit_transform"):
            self._check_fit_leakage(node, func_name)

        self.generic_visit(node)

    def _get_func_name(self, node: ast.AST) -> str:
        """Extract function name from Call node."""
        if isinstance(node, ast.Name):
            return node.id
        elif isinstance(node, ast.Attribute):
            return node.attr
        return ""

    def _check_train_test_split(self, node: ast.Call) -> None:
        """Check if train_test_split respects temporal ordering (T003)."""
        shuffle_arg = None

        # Check keywords
        for keyword in node.keywords:
            if keyword.arg == "shuffle":
                shuffle_arg = keyword.value
                break

        # Default for train_test_split is shuffle=True.
        # We require shuffle=False (explicitly) to avoid T003.
        is_shuffle_false = False

        if shuffle_arg:
            # The value of a variable is unknown here, so only a literal False counts
            if isinstance(shuffle_arg, ast.Constant) and shuffle_arg.value is False:
                is_shuffle_false = True

        if not is_shuffle_false:
            rule = RULES["T003"]
            self.violations.append(
                Violation(
                    rule_id=rule.id,
                    message=rule.description + " (shuffle must be explicitly False)",
                    filename=self.filename,
                    lineno=node.lineno,
                    col_offset=node.col_offset,
                    severity=rule.severity,
                    context="Random splitting violates temporal causality",
                )
            )

    def _check_fit_leakage(self, node: ast.Call, func_name: str) -> None:
        """
        T002: fitting on what looks like raw data instead of the training split.
        Heuristic: If arg[0] is 'df', 'data', 'X', it might be leaky.
        If it is 'X_train', 'train_df', etc., it's likely safe.
        """
        if not node.args:
            return

        arg0 = node.args[0]
        arg_name = ""
        if isinstance(arg0, ast.Name):
            arg_name = arg0.id
        elif isinstance(arg0, ast.Attribute):
            arg_name = arg0.attr

        if not arg_name:
            return

        name_lower = arg_name.lower()

        if any(s in name_lower for s in SAFE_SUBSTRING_NAMES):
            return  # Explicitly safe

        is_suspicious = False

        if name_lower in UNSAFE_EXACT_NAMES:
            is_suspicious = True
        elif _has_unsafe_word(name_lower):
            is_suspicious = True

        if is_suspicious:
            rule = RULES["T002"]
            self.violations.append(
                Violation(
                    rule_id=rule.id,
                    message=(
                        f"{func_name}() called on potential non-training data "
                        f"'{arg_name}'. Ensure only training split is used."
                    ),
                    filename=self.filename,
                    lineno=node.lineno,
                    col_offset=node.col_offset,
                    severity=rule.severity,
                    context=f"Fitting model on {arg_name}",
                )
            )


def analyze_path(
    filepath: Path,
    source_override: Optional[str] = None,
    mapper_override: Optional[NotebookMapper] = None,
) -> Tuple[List[Violation], str]:
    """
    Core analysis logic: Read -> Parse -> Hash -> Analyze -> Map.
    Returns (violations, content_hash).

    Can raise (e.g. FileNotFoundError, PermissionError, or parser errors).
    Intended for use via the runner, which catches exceptions and reports them as E000.
    """
    source = ""
    mapper: Optional[NotebookMapper] = None

    if source_override is not None:
        source = source_override
        mapper = mapper_override
    else:
        # Default path-based loading
        if filepath.suffix == ".ipynb":
            source, mapper = parse_notebook(filepath)
        else:
            # utf-8-sig drops a leading byte order mark that ast.parse rejects
            with open(filepath, "r", encoding="utf-8-sig") as f:
                source = f.read()

    content_hash = ContentCache.compute_hash(source)
    violations = analyze_code(source, filename=str(filepath))

    if mapper:
        violations = map_violations(violations, mapper)

    return violations, content_hash


def analyze_file(filepath: Path, cache_root: Optional[Path] = None) -> List[Violation]:
    """
    Analyze a file for violations, using caching.
    """
    try:
        # Determine cache root intelligently if not provided
        if not cache_root:
            from .config import find_pyproject_toml

            pyproj = find_pyproject_toml(filepath)
            if pyproj:
                cache_root = pyproj.parent
            else:
                cache_root = filepath.parent if filepath.parent else Path.cwd()

        cache = ContentCache(cache_root)

        # Read and hash once to check cache
        source = ""
        mapper: Optional[NotebookMapper] = None
        if filepath.suffix == ".ipynb":
            source, mapper = parse_notebook(filepath)
        else:
            # utf-8-sig drops a leading byte order mark that ast.parse rejects
            with open(filepath, "r", encoding="utf-8-sig") as f:
                source = f.read()

        content_hash = ContentCache.compute_hash(source)
        cached_violations = cache.get(filepath, content_hash)

        if cached_violations is not None:
            return cached_violations

        # Cache miss: use already-read source (single read)
        violations = analyze_code(source, filename=str(filepath))
        if mapper:
            violations = map_violations(violations, mapper)
        cache.set(filepath, content_hash, violations)
        return violations

    except SyntaxError as e:
        return [
            Violation(
                rule_id="E001",
                message=f"Syntax error: {e}",
                filename=str(filepath),
                lineno=e.lineno or 0,
                col_offset=e.offset or 0,
                severity="error",
            )
        ]
    except Exception as e:
        return [
            Violation(
                rule_id="E000",
                message=f"Analysis error: {str(e)}",
                filename=str(filepath),
                lineno=0,
                col_offset=0,
                severity="error",
            )
        ]


def analyze_code(source: str, filename: str = "<string>") -> List[Violation]:
    """Analyze a string of Python code for temporal leakage violations."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as e:
        return [
            Violation(
                rule_id="E001",
                message=f"Syntax error: {e}",
                filename=filename,
                lineno=e.lineno or 0,
                col_offset=e.offset or 0,
                severity="error",
            )
        ]
    analyzer = TemporalAnalyzer(filename)
    analyzer.visit(tree)

    # Filter with suppressions
    suppressions = extract_suppressions(source)
    if not suppressions:
        return analyzer.violations

    filtered_violations = []
    for v in analyzer.violations:
        line_suppressions = suppressions.get(v.lineno, set())
        if v.rule_id not in line_suppressions:
            filtered_violations.append(v)

    return filtered_violations
