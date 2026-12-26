"""Review Python syntax without importing or executing the scanned file."""

import ast
from collections.abc import Callable

from app.domains.code_health.signals import Rule

_UNKNOWN = object()


def _value(node: ast.expr) -> object:
    """Only hashable built-in constants. Never fold arbitrary expressions."""
    if isinstance(node, ast.Constant):
        value: object = node.value
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant):
        number = node.operand.value
        if type(number) in (int, float, complex):
            if isinstance(node.op, ast.USub):
                return -number
            if isinstance(node.op, ast.UAdd):
                return number
    return _UNKNOWN


def _length(node: ast.expr) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str | bytes):
        return len(node.value)
    if isinstance(node, ast.List | ast.Tuple) and not any(
        isinstance(item, ast.Starred) for item in node.elts
    ):
        return len(node.elts)
    return None


def _literal(node: ast.expr) -> bool:
    return isinstance(node, ast.List | ast.Tuple | ast.Set | ast.Dict | ast.JoinedStr) or (
        _value(node) is not _UNKNOWN
    )


def _compare_by_value(node: ast.expr) -> bool:
    # Keep singleton identity checks such as "is None" and "is False".
    return type(_value(node)) in (str, bytes, int, float, complex)


class PythonReview(ast.NodeVisitor):
    """One traversal. Findings describe local expressions, not reachability."""

    def __init__(self, flag: Callable[[Rule, int], None]):
        self.flag = flag
        self.is_async = False

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        previous = self.is_async
        self.is_async = isinstance(node, ast.AsyncFunctionDef)
        for default in node.args.defaults + node.args.kw_defaults:
            if isinstance(default, ast.List | ast.Set | ast.Dict):
                self.flag("mutable_default", default.lineno)
        if (node.end_lineno or node.lineno) - node.lineno >= 100:
            self.flag("large_function", node.lineno)
        self.generic_visit(node)
        self.is_async = previous

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if _literal(func):
            self.flag("literal_call", node.lineno)
        elif (
            self.is_async
            and isinstance(func, ast.Attribute)
            and func.attr == "sleep"
            and isinstance(func.value, ast.Name)
            and func.value.id == "time"
        ):
            self.flag("blocking_sleep", node.lineno)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        broad = node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}
        )
        if broad and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            self.flag("silent_error", node.lineno)
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        # A dynamic operand could overload these operators. In particular,
        # percent formatting on a string with a zero argument is valid.
        if isinstance(node.op, ast.Div | ast.FloorDiv | ast.Mod):
            divisor = _value(node.right)
            if (
                type(divisor) in (int, float)
                and divisor == 0
                and type(_value(node.left)) in (int, float)
            ):
                self.flag("zero_division", node.lineno)
        self.generic_visit(node)

    def visit_Dict(self, node: ast.Dict) -> None:
        seen: set[object] = set()
        for key in node.keys:
            if key is None:  # **mapping
                continue
            value = _value(key)
            if value is _UNKNOWN:
                continue
            if value in seen:
                self.flag("duplicate_key", key.lineno)
            seen.add(value)
        self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        if isinstance(node.test, ast.Tuple) and any(
            not isinstance(item, ast.Starred) for item in node.test.elts
        ):
            self.flag("tuple_assert", node.lineno)
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        left = node.left
        for op, right in zip(node.ops, node.comparators, strict=True):
            if isinstance(op, ast.Is | ast.IsNot) and (
                _compare_by_value(left) or _compare_by_value(right)
            ):
                self.flag("literal_identity", node.lineno)
                break
            left = right
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        length = _length(node.value)
        if length is not None:
            if isinstance(node.slice, ast.Slice):
                step = _value(node.slice.step) if node.slice.step is not None else None
                if type(step) is int and step == 0:
                    self.flag("zero_slice_step", node.lineno)
            else:
                index = _value(node.slice)
                if type(index) is int and not -length <= index < length:
                    self.flag("index_out_of_range", node.lineno)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        size = _length(node.value)
        if size is not None:
            for target in node.targets:
                if isinstance(target, ast.Tuple | ast.List):
                    expected = _length(target)
                    if expected is not None and size != expected:
                        self.flag("unpack_mismatch", target.lineno)
                        break
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        if node.exc is not None and _literal(node.exc):
            self.flag("invalid_raise", node.lineno)
        self.generic_visit(node)
