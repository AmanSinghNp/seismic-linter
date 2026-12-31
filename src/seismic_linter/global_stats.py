"""
T001: a statistic of a whole series that is applied back to the same series.

(x - x.mean()) / x.std() lets the first sample see the last one. Printing x.mean(),
an error metric, or a test set normalized with training statistics does not, so a
statistic alone is not reported. This pass follows statistics through plain assignments
and reports one where it meets the data it came from.
"""

import ast
import re
from typing import Dict, FrozenSet, List, NamedTuple, Optional, Set

STATISTICS = {
    "mean",
    "std",
    "var",
    "min",
    "max",
    "median",
    "quantile",
    "percentile",
    "ptp",
    "amin",
    "amax",
    "average",
    "nanmean",
    "nanstd",
    "nanvar",
    "nanmin",
    "nanmax",
    "nanmedian",
    "nanquantile",
    "nanpercentile",
}

# Calls that turn a series into a number. Nothing inside them reaches single samples.
REDUCTIONS = STATISTICS | {
    "sum",
    "nansum",
    "prod",
    "any",
    "all",
    "count",
    "count_nonzero",
    "norm",
    "argmax",
    "argmin",
    "len",
}

# Statistics of these cover part of the past or one group, not the whole series
WINDOWED = {"groupby", "rolling", "expanding", "resample", "ewm"}

# Calls whose result still is the statistic they receive
PASS_THROUGH = {
    "abs",
    "absolute",
    "fabs",
    "sqrt",
    "square",
    "pow",
    "power",
    "log",
    "log10",
    "exp",
    "float",
    "int",
    "round",
    "item",
    "max",
    "min",
    "maximum",
    "minimum",
    "clip",
    "clamp",
    "asarray",
    "array",
}

# Calls whose result has the same samples as their input
SAME_DATA = {
    "asarray",
    "array",
    "to_numpy",
    "copy",
    "astype",
    "numpy",
    "Series",
    "DataFrame",
    "tensor",
    "from_numpy",
    "as_tensor",
    "reset_index",
    "dropna",
    "fillna",
    "sort_values",
}

# Calls that combine their arguments, or their receiver and arguments, sample by sample
ELEMENTWISE = {
    "add",
    "sub",
    "subtract",
    "mul",
    "multiply",
    "div",
    "divide",
    "truediv",
    "true_divide",
    "where",
    "mask",
    "clip",
    "fillna",
    "assign",
    "gt",
    "ge",
    "lt",
    "le",
    "greater",
    "less",
}

ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod)
SCALAR_ATTRIBUTES = {"shape", "size", "ndim", "dtype", "columns"}
MODULES = {"np", "numpy", "torch", "pd", "pandas", "math", "jnp", "tf", "stats"}

# Words that name data which does not run to the end of the series
PARTIAL = re.compile(
    r"(?:x|y|df|data)?(?:train|trn|win(?:dow)?(?:s|ed)?$|segment|batch|chunk)"
)

# Time stamps are known in advance, so t - t.min() or a cut-off date leaks nothing
TIME = {"t", "time", "times", "timestamp", "timestamps", "date", "dates", "datetime"}


class Statistic(NamedTuple):
    """One call such as x.mean(), and the names of the data it covers."""

    node: ast.Call
    name: str
    data: FrozenSet[str]


class _Names:
    """What the variables of a scope hold."""

    def __init__(self) -> None:
        self.statistics: Dict[str, List[Statistic]] = {}
        #: Data a variable was taken from: train = df[:n] comes from df
        self.sources: Dict[str, Set[str]] = {}
        #: Variables that hold every sample of their source
        self.complete: Set[str] = set()
        #: Variables that stop before the end of the series, and boolean masks
        self.partial: Set[str] = set()

    def copy(self) -> "_Names":
        new = _Names()
        new.statistics = dict(self.statistics)
        new.sources = dict(self.sources)
        new.complete = set(self.complete)
        new.partial = set(self.partial)
        return new

    def forget(self, name: str) -> None:
        self.statistics.pop(name, None)
        self.sources.pop(name, None)
        self.complete.discard(name)
        self.partial.discard(name)


def _call_name(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def _variable(expr: ast.AST) -> Optional[str]:
    """'x' for a plain name and 'self.x' for an attribute of self, otherwise None."""
    if isinstance(expr, ast.Name):
        return expr.id
    if (
        isinstance(expr, ast.Attribute)
        and isinstance(expr.value, ast.Name)
        and expr.value.id in ("self", "cls")
    ):
        return f"{expr.value.id}.{expr.attr}"
    return None


def _is_partial_name(name: str) -> bool:
    words = re.split(r"[^a-z0-9]+", name.lower())
    return any(PARTIAL.match(word) for word in words)


def _is_time(expr: ast.AST) -> bool:
    """True for df["time"], df.index, times and similar."""
    name = ""
    if isinstance(expr, ast.Name):
        name = expr.id
    elif isinstance(expr, ast.Attribute):
        name = expr.attr
        if name == "values":
            return _is_time(expr.value)
    elif isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant):
        name = str(expr.slice.value)
    words = re.split(r"[^a-z0-9]+", name.lower())
    return name == "index" or words[-1] in TIME


class GlobalStatistics(ast.NodeVisitor):
    """Collects the statistics of a module that are applied back to their own data."""

    def __init__(self) -> None:
        self.found: Dict[ast.Call, Statistic] = {}
        self.names = _Names()
        self.modules = set(MODULES)
        self.reduced = False  # inside a call or assertion that yields one number

    # --- What an expression holds ---

    def _receiver(self, call: ast.Call) -> Optional[ast.AST]:
        """The data a method is called on. None for a function such as np.mean(x)."""
        if not isinstance(call.func, ast.Attribute):
            return None
        root: ast.AST = call.func.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if isinstance(root, ast.Name) and root.id in self.modules:
            return None
        return call.func.value

    def _operand(self, call: ast.Call) -> Optional[ast.AST]:
        receiver = self._receiver(call)
        if receiver is not None:
            return receiver
        return call.args[0] if call.args else None

    def _is_windowed(self, expr: Optional[ast.AST]) -> bool:
        """True for df.rolling(9), df.groupby("a").b and similar."""
        while expr is not None:
            if isinstance(expr, ast.Call):
                if _call_name(expr) in WINDOWED:
                    return True
                expr = self._receiver(expr)
            elif isinstance(expr, (ast.Attribute, ast.Subscript)):
                expr = expr.value
            else:
                return False
        return False

    def _reduces(self, call: ast.Call) -> bool:
        """True if a call turns a series into a number."""
        name = _call_name(call)
        if name not in REDUCTIONS or self._is_windowed(self._operand(call)):
            return False
        if isinstance(call.func, ast.Name) and len(call.args) != 1:
            return False  # max(a, b) compares its arguments
        return True

    def _is_mask(self, index: ast.AST) -> bool:
        """True for an index that selects rows by a condition."""
        for node in ast.walk(index):
            if isinstance(node, ast.Compare):
                return True
            name = _variable(node)
            if name and (
                name in self.names.partial
                or "mask" in name.lower()
                or _is_partial_name(name)
            ):
                return True
        return False

    def _is_partial(self, expr: ast.AST) -> bool:
        """True if an expression covers part of a series, as in df[:n].close."""
        while True:
            name = _variable(expr)
            if name:
                return name in self.names.partial or _is_partial_name(name)
            if isinstance(expr, ast.Subscript):
                index = expr.slice
                parts = index.elts if isinstance(index, ast.Tuple) else [index]
                for part in parts:
                    if isinstance(part, ast.Slice):
                        if part.upper is not None:
                            return True
                    elif self._is_mask(part):
                        return True
                expr = expr.value
            elif isinstance(expr, ast.Attribute):
                expr = expr.value
            elif isinstance(expr, ast.Call):
                operand = self._operand(expr)
                if operand is None:
                    return False
                expr = operand
            elif isinstance(expr, ast.BinOp):
                return self._is_partial(expr.left) or self._is_partial(expr.right)
            elif isinstance(expr, ast.UnaryOp):
                expr = expr.operand
            else:
                return False

    def _data(self, expr: Optional[ast.AST], complete: bool = False) -> Set[str]:
        """
        Names of the series whose samples an expression holds.

        A variable counts as the series it was taken from. With complete=True that is
        only so if it holds every sample.
        """
        if expr is None:
            return set()
        name = _variable(expr)
        if name:
            if name in self.names.statistics or name in self.modules:
                return set()
            found = {name}
            if not complete or name in self.names.complete:
                found |= self.names.sources.get(name, set())
            return found
        parts: List[Optional[ast.AST]] = []
        if isinstance(expr, ast.Attribute):
            if expr.attr not in SCALAR_ATTRIBUTES:
                parts = [expr.value]
        elif isinstance(expr, (ast.Subscript, ast.Starred)):
            parts = [expr.value]
        elif isinstance(expr, ast.BinOp):
            parts = [expr.left, expr.right]
        elif isinstance(expr, ast.UnaryOp):
            parts = [expr.operand]
        elif isinstance(expr, ast.Compare):
            parts = [expr.left, *expr.comparators]
        elif isinstance(expr, ast.IfExp):
            parts = [expr.body, expr.orelse]
        elif isinstance(expr, (ast.Tuple, ast.List)):
            parts = list(expr.elts)
        elif isinstance(expr, ast.Call) and not self._reduces(expr):
            parts = [self._receiver(expr), *expr.args]
        return set().union(*(self._data(part, complete) for part in parts))

    def _statistics(self, expr: Optional[ast.AST]) -> List[Statistic]:
        """Statistics whose value an expression carries, as in x.std() + 1e-9."""
        if expr is None:
            return []
        name = _variable(expr)
        if name:
            return self.names.statistics.get(name, [])
        parts: List[Optional[ast.AST]] = []
        if isinstance(expr, ast.Call):
            call = _call_name(expr)
            operand = self._operand(expr)
            if call in STATISTICS and operand is not None and self._reduces(expr):
                data = self._data(operand, complete=True)
                if data:
                    if self._is_partial(operand) or _is_time(operand):
                        return []
                    return [Statistic(expr, call, frozenset(data))]
            if call in PASS_THROUGH:
                parts = [self._receiver(expr), *expr.args]
        elif isinstance(expr, ast.BinOp):
            parts = [expr.left, expr.right]
        elif isinstance(expr, ast.UnaryOp):
            parts = [expr.operand]
        elif isinstance(expr, ast.BoolOp):
            parts = list(expr.values)
        elif isinstance(expr, ast.IfExp):
            parts = [expr.body, expr.orelse]
        elif isinstance(expr, (ast.Tuple, ast.List)):
            parts = list(expr.elts)
        elif isinstance(expr, (ast.Subscript, ast.Attribute, ast.NamedExpr)):
            parts = [expr.value]
        return [stat for part in parts for stat in self._statistics(part)]

    # --- Where a statistic meets its data ---

    def _apply(self, value: Optional[ast.AST], data: Set[str]) -> None:
        if self.reduced or not data:
            return
        for stat in self._statistics(value):
            if stat.data & data:
                self.found[stat.node] = stat

    def _visit_reduced(self, node: ast.AST) -> None:
        outer, self.reduced = self.reduced, True
        self.generic_visit(node)
        self.reduced = outer

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ARITHMETIC):
            self._apply(node.left, self._data(node.right))
            self._apply(node.right, self._data(node.left))
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        sides = [node.left, *node.comparators]
        for left, right in zip(sides, sides[1:]):
            self._apply(left, self._data(right))
            self._apply(right, self._data(left))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if _call_name(node) in ELEMENTWISE:
            receiver = self._receiver(node)
            data = self._data(receiver)
            if receiver is None:
                data = set().union(*(self._data(arg) for arg in node.args))
            for value in [*node.args, *(keyword.value for keyword in node.keywords)]:
                self._apply(value, data)
        # A sum along another axis than time still gives one value per sample
        over_time = all(
            isinstance(k.value, ast.Constant) and k.value.value in (0, None)
            for k in node.keywords
            if k.arg in ("axis", "dim")
        )
        if self._reduces(node) and over_time:
            self._visit_reduced(node)
        else:
            self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        self._visit_reduced(node)

    # --- Assignments and scopes ---

    def _bind(self, target: ast.AST, value: ast.AST) -> None:
        """Remember what a target holds after target = value."""
        if isinstance(target, (ast.Tuple, ast.List)):
            if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(
                target.elts
            ):
                for one, part in zip(target.elts, value.elts):
                    self._bind(one, part)
            else:
                split = (
                    isinstance(value, ast.Call)
                    and _call_name(value) == "train_test_split"
                )
                sources = self._data(value) if split else set()
                for one in target.elts:
                    self._bind_part(one, sources)
            return
        if isinstance(target, ast.Subscript) or (
            isinstance(target, ast.Attribute) and _variable(target) is None
        ):
            # df["level"] = df["x"].mean() writes it to every row
            self._apply(value, self._data(target))
            return
        name = _variable(target)
        if name is None:
            return

        data = self._data(value)
        statistics = [] if data else self._statistics(value)
        partial = self._is_partial(value) or isinstance(value, ast.Compare)
        selection = self._is_selection(value)
        self.names.forget(name)
        if statistics:
            self.names.statistics[name] = statistics
        if selection:
            self.names.sources[name] = data - {name}
            if partial:
                self.names.partial.add(name)
            else:
                if self._is_whole(value):
                    self.names.complete.add(name)
        elif isinstance(value, ast.Compare):
            self.names.partial.add(name)

    def _bind_part(self, target: ast.AST, sources: Set[str]) -> None:
        """Bind a variable that receives some samples of its sources."""
        if isinstance(target, (ast.Tuple, ast.List)):
            for one in target.elts:
                self._bind_part(one, sources)
            return
        name = _variable(target)
        if name:
            self.names.forget(name)
            self.names.sources[name] = sources - {name}

    def _is_selection(self, expr: ast.AST) -> bool:
        """True if an expression only selects from a series: df["x"][:n].to_numpy()."""
        while _variable(expr) is None:
            if isinstance(expr, (ast.Attribute, ast.Subscript)):
                expr = expr.value
            elif isinstance(expr, ast.Call) and _call_name(expr) in SAME_DATA:
                operand = self._operand(expr)
                if operand is None:
                    return False
                expr = operand
            else:
                return False
        return True

    def _is_whole(self, expr: ast.AST) -> bool:
        """True if a selection keeps every row, unlike x[n:] or x[i]."""
        while _variable(expr) is None:
            if isinstance(expr, ast.Subscript):
                index = expr.slice
                column = isinstance(index, ast.Constant) and isinstance(
                    index.value, str
                )
                if not (column or isinstance(index, ast.List)):
                    return False
                expr = expr.value
            elif isinstance(expr, ast.Attribute):
                expr = expr.value
            elif isinstance(expr, ast.Call):
                expr = self._operand(expr) or expr.func
            else:
                return False
        return True

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for target in node.targets:
            self._bind(target, node.value)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self.visit(node.value)
            self._bind(node.target, node.value)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self._bind(node.target, node.value)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.op, ARITHMETIC):
            self._apply(node.value, self._data(node.target))

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        self._bind_part(node.target, self._data(node.iter))
        for statement in [*node.body, *node.orelse]:
            self.visit(statement)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.visit(node.iter)
        self._bind_part(node.target, self._data(node.iter))
        for condition in node.ifs:
            self.visit(condition)

    def _visit_scope(self, node: ast.AST, parameters: List[ast.arg]) -> None:
        outer = self.names
        self.names = outer.copy()
        for parameter in parameters:
            self.names.forget(parameter.arg)
        # Loop variables of a comprehension have to be known before its element
        for generator in getattr(node, "generators", []):
            self.visit(generator)
        self.generic_visit(node)
        self.names = outer

    def _visit_function(self, node) -> None:
        outer, self.reduced = self.reduced, False
        a = node.args
        extra = [arg for arg in (a.vararg, a.kwarg) if arg is not None]
        self._visit_scope(node, [*a.posonlyargs, *a.args, *a.kwonlyargs, *extra])
        self.reduced = outer

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = _visit_function

    def _visit_plain_scope(self, node: ast.AST) -> None:
        self._visit_scope(node, [])

    visit_ClassDef = visit_ListComp = visit_SetComp = _visit_plain_scope
    visit_DictComp = visit_GeneratorExp = _visit_plain_scope

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.modules.add(alias.asname or alias.name.split(".")[0])


def find_global_statistics(tree: ast.AST) -> List[Statistic]:
    """Statistics applied back to the whole series they came from, in source order."""
    visitor = GlobalStatistics()
    visitor.visit(tree)
    return sorted(
        visitor.found.values(), key=lambda s: (s.node.lineno, s.node.col_offset)
    )
