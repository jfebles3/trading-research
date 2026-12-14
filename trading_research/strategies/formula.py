"""A closed expression language. No Python compilation, imports, attribute access or dynamic dispatch."""
import ast
import operator

import pandas as pd

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.Lt: operator.lt, ast.Gt: operator.gt,
       ast.LtE: operator.le, ast.GtE: operator.ge, ast.Eq: operator.eq}
WINDOWS = {"mean": lambda x, n: x.rolling(n).mean(), "std": lambda x, n: x.rolling(n).std(),
           "highest": lambda x, n: x.rolling(n).max(), "lowest": lambda x, n: x.rolling(n).min(),
           "lag": lambda x, n: x.shift(n), "change": lambda x, n: x.pct_change(n, fill_method=None),
           "ema": lambda x, n: x.ewm(span=n, adjust=False, min_periods=n).mean()}


def parse(formula):
    if not isinstance(formula, dict) or set(formula) != {"buy", "sell"}:
        raise ValueError("Supply buy and sell formulas.")
    for key in ("buy", "sell"):
        text = formula[key]
        if not isinstance(text, str) or len(text) > 512:
            raise ValueError("Expected a short expression.")
        try:
            node = ast.parse(text.strip(), mode="eval").body
        except (SyntaxError, RecursionError, ValueError):
            raise ValueError("Invalid formula.") from None
        if len(list(ast.walk(node))) > 100:
            raise ValueError("Formula too complex.")
        yield node


def evaluate(formula, periods, close=None, spy=None):
    """Return (value, required history) per expression. Validation walks the same tree without data."""
    if set(periods) & {"close", "spy"}:
        raise ValueError("Reserved formula input.")
    inputs = {"close": close, "spy": spy}

    def visit(node):
        if isinstance(node, ast.Name) and node.id in inputs:
            return inputs[node.id], 1
        if isinstance(node, ast.Name) and node.id in periods:
            return float(periods[node.id]), 0
        if isinstance(node, ast.Constant) and type(node.value) in (float, int) and abs(node.value) <= 1e6:
            return float(node.value), 0
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value, days = visit(node.operand)
            return (-value if close is not None else None), days
        if isinstance(node, ast.BinOp):
            op, left, right = type(node.op), node.left, node.right
        elif isinstance(node, ast.Compare) and len(node.ops) == 1:
            op, left, right = type(node.ops[0]), node.left, node.comparators[0]
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in WINDOWS
              and not node.keywords and len(node.args) == 2):
            arg, window = node.args
            n = (periods.get(window.id) if isinstance(window, ast.Name) else
                 window.value if isinstance(window, ast.Constant) else None)
            value, days = visit(arg)
            if not days or type(n) is not int or not 1 <= n <= 2520:
                raise ValueError("Use a price expression and a positive window of at most 2520 sessions.")
            return (WINDOWS[node.func.id](value, n) if close is not None else None), days + n
        else:
            raise ValueError("Unsupported formula syntax.")
        if op not in OPS:
            raise ValueError("Unsupported operator.")
        a, da = visit(left)
        b, db = visit(right)
        return (OPS[op](a, b) if close is not None else None), max(da, db)

    return [visit(node) for node in parse(formula)]


def warmup(formula, **periods):
    return max(days for _, days in evaluate(formula, periods))


def signals(close, spy, formula, **periods):
    benchmark = pd.DataFrame({s: spy for s in close.columns})
    return tuple(value for value, _ in evaluate(formula, periods, close, benchmark))
