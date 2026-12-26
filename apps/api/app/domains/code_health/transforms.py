"""Small, conservative source edits for findings emitted by the Python scanner."""

import ast
import math
import re


def _offset(lines: list[bytes], line: int, column: int = 0) -> int:
    # AST columns count UTF-8 bytes, including when the caller supplied a Unicode string.
    return sum(map(len, lines[: line - 1])) + column


def _only(matches):
    if len(matches) != 1:
        raise ValueError("Expected exactly one eligible finding at this line")
    return matches[0]


def _mutable(tree, lines, line, newline):
    matches = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        args = fn.args
        positional = args.posonlyargs + args.args
        defaults = args.defaults + args.kw_defaults
        params = positional[len(positional) - len(args.defaults) :] + args.kwonlyargs
        for param, default in zip(params, defaults, strict=True):
            if isinstance(default, ast.List | ast.Dict | ast.Set) and default.lineno == line:
                matches.append((fn, param, default))
    fn, param, default = _only(matches)
    if fn not in tree.body or fn.decorator_list or fn.type_comment or param.annotation:
        raise ValueError(
            "Only plain module functions with unannotated target parameters are supported"
        )
    if default.end_lineno != line or fn.lineno == fn.body[0].lineno:
        raise ValueError("Expected a single-line literal and a separate function body")
    try:
        ast.literal_eval(default)
    except (TypeError, ValueError, SyntaxError, OverflowError) as exc:
        raise ValueError("Only literal collection contents may be moved") from exc
    # Keep the docstring as the first statement. Do not split a suite joined by semicolons.
    body_index = int(ast.get_docstring(fn, clean=False) is not None)
    if len(fn.body) <= body_index:
        raise ValueError("No statement after the docstring")
    first = fn.body[body_index]
    if body_index and first.lineno == fn.body[0].end_lineno:
        raise ValueError("Cannot split a docstring and statement on one line")
    if getattr(first, "decorator_list", None):
        raise ValueError("Cannot insert between a decorator and its definition")
    indent = lines[first.lineno - 1][: first.col_offset]
    if not indent or indent.strip(b" \t") or (b" " in indent and b"\t" in indent):
        raise ValueError("Expected a standalone statement with consistent indentation")
    if any(
        isinstance(n, ast.Compare)
        and any(isinstance(v, ast.Name) and v.id == param.arg for v in [n.left, *n.comparators])
        and any(isinstance(v, ast.Constant) and v.value is None for v in [n.left, *n.comparators])
        for n in ast.walk(fn)
    ):
        raise ValueError("Parameter already has explicit None semantics")
    start = _offset(lines, line, default.col_offset)
    end = _offset(lines, line, default.end_col_offset)
    literal = lines[line - 1][default.col_offset : default.end_col_offset]
    name = param.arg.encode()
    guard = (
        indent
        + b"if "
        + name
        + b" is None:"
        + newline
        + indent * 2
        + name
        + b" = "
        + literal
        + newline
    )
    insertion = _offset(lines, first.lineno)
    # Require execution of the assignment inside the new guard. An explicit
    # argument can reach the function and skip this line entirely.
    return [(start, end, b"None"), (insertion, insertion, guard)], first.lineno + 1


def _check_imports(tree, fn):
    """Reject ambiguous bindings, including shadowing by parameters, patterns or local imports."""
    names = {"time", "asyncio"}
    imports = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                if name == "*":
                    raise ValueError("Wildcard import prevents name resolution")
                if name not in names:
                    continue
                if (
                    not isinstance(node, ast.Import)
                    or alias.asname
                    or alias.name != name
                    or node not in tree.body
                    or node.lineno >= fn.lineno
                    or name in imports
                ):
                    raise ValueError("Ambiguous module import")
                imports[name] = node
        if isinstance(node, ast.Name) and node.id in names and not isinstance(node.ctx, ast.Load):
            raise ValueError("Shadowed module name")
        if isinstance(node, ast.arg) and node.arg in names:
            raise ValueError("Shadowed module parameter")
        if getattr(node, "name", None) in names and not isinstance(node, ast.alias):
            raise ValueError("Shadowed module binding")
        if isinstance(node, ast.MatchMapping) and node.rest in names:
            raise ValueError("Shadowed pattern binding")
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            if isinstance(node.value, ast.Name) and node.value.id in names:
                raise ValueError("Modified module attribute")
    if "time" not in imports:
        raise ValueError("Expected an explicit module-level import time")
    if "asyncio" not in imports and any(
        isinstance(node, ast.Name) and node.id == "asyncio" for node in ast.walk(tree)
    ):
        raise ValueError("Unresolved asyncio binding")
    return imports


def _sleep(tree, lines, line, newline):
    call = _only(
        [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and node.lineno == line
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "sleep"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "time"
        ]
    )
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    statement = parents[call]
    if not isinstance(statement, ast.Expr):
        raise ValueError("Expected a standalone sleep statement")
    fn = statement
    while not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef | ast.Module | ast.ClassDef):
        fn = parents[fn]
    if not isinstance(fn, ast.AsyncFunctionDef) or fn not in tree.body or fn.decorator_list:
        raise ValueError("Expected an undecorated module-level async function")
    if len(call.args) != 1 or call.keywords or not isinstance(call.args[0], ast.Constant):
        raise ValueError("Expected one literal delay")
    delay = call.args[0].value
    if (
        type(delay) not in (int, float)
        or delay < 0
        or (isinstance(delay, float) and not math.isfinite(delay))
    ):
        raise ValueError("Expected a finite nonnegative delay")
    if (
        call.func.end_lineno != line
        or lines[line - 1][call.col_offset : call.func.end_col_offset] != b"time.sleep"
    ):
        raise ValueError("Unexpected sleep expression")
    imports = _check_imports(tree, fn)
    edits = [
        (
            _offset(lines, line, call.col_offset),
            _offset(lines, line, call.func.end_col_offset),
            b"await asyncio.sleep",
        )
    ]
    if "asyncio" not in imports:
        pos = _offset(lines, imports["time"].end_lineno + 1)
        edits.append((pos, pos, b"import asyncio" + newline))
    return edits, line + int("asyncio" not in imports)


def _tuple_assert(tree, lines, line, newline):
    statement = _only([n for n in ast.walk(tree) if isinstance(n, ast.Assert) and n.lineno == line])
    test = statement.test
    if (
        not isinstance(test, ast.Tuple)
        or len(test.elts) != 2
        or statement.msg is not None
        or statement.end_lineno != line
        or not isinstance(test.elts[1], ast.Constant)
        or type(test.elts[1].value) is not str
        or isinstance(test.elts[0], ast.Tuple | ast.Starred)
    ):
        raise ValueError("Expected a single-line assertion pair with a literal message")
    row = lines[line - 1]
    if row[: statement.col_offset].strip() or row[statement.end_col_offset :].lstrip().startswith(
        b";"
    ):
        raise ValueError("Expected a standalone assertion")
    # Keep the exact expressions, including any parentheses needed for a
    # named expression. Verify that only the outer tuple is eliminated.
    raw = row[test.col_offset : test.end_col_offset]
    if not raw.startswith(b"(") or not raw.endswith(b")"):
        raise ValueError("Expected parentheses around the assertion pair")
    candidate = b"assert " + raw[1:-1].strip()
    parsed = ast.parse(candidate.decode("utf-8")).body
    if len(parsed) != 1 or ast.dump(parsed[0]) != ast.dump(ast.Assert(*test.elts)):
        raise ValueError("Ambiguous assertion")
    return [
        (
            _offset(lines, line, statement.col_offset),
            _offset(lines, line, statement.end_col_offset),
            candidate,
        )
    ], line


def _identity(tree, lines, line, newline):
    comparison = _only(
        [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Compare)
            and n.lineno == line
            and any(isinstance(op, ast.Is | ast.IsNot) for op in n.ops)
        ]
    )
    if len(comparison.ops) != 1 or comparison.end_lineno != line:
        raise ValueError("Expected one single-line comparison")
    left, right = comparison.left, comparison.comparators[0]
    literal, variable = (left, right) if isinstance(left, ast.Constant) else (right, left)
    if (
        not isinstance(literal, ast.Constant)
        or type(literal.value) not in (str, bytes, float, int, complex)
        or not isinstance(variable, ast.Name)
    ):
        raise ValueError("Expected a variable and a literal value")
    # Tracing proves line execution only. Do not change short-circuited
    # comparisons or a different statement on the same physical line.
    parent = next(n for n in ast.walk(tree) if comparison in ast.iter_child_nodes(n))
    if (
        not (
            (isinstance(parent, ast.Return) and parent.value is comparison)
            or (isinstance(parent, ast.If | ast.Assert) and parent.test is comparison)
        )
        or parent.lineno != line
        or lines[line - 1][: parent.col_offset].strip()
    ):
        raise ValueError("Expected a direct return, if or assert comparison")
    gap = lines[line - 1][left.end_col_offset : right.col_offset]
    if not re.fullmatch(rb"[ \t]+is(?:[ \t]+not)?[ \t]+", gap):
        raise ValueError("Ambiguous identity comparison")
    operator = b" != " if isinstance(comparison.ops[0], ast.IsNot) else b" == "
    return [
        (
            _offset(lines, line, left.end_col_offset),
            _offset(lines, line, right.col_offset),
            operator,
        )
    ], line


BUILDERS = {
    "blocking_sleep": _sleep,
    "mutable_default": _mutable,
    "tuple_assert": _tuple_assert,
    "literal_identity": _identity,
}


def plan_transform(source: str, rule: str, line: int) -> tuple[str, int]:
    """Return the replacement source and the precise line a regression test must execute."""
    if type(line) is not int or line < 1 or rule not in BUILDERS:
        raise ValueError("Unsupported rule or line")
    raw = source.encode("utf-8")
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    if b"\r" in raw.replace(b"\r\n", b""):
        raise ValueError("Unsupported line endings")
    lines = [part + b"\n" for part in raw.split(b"\n")]
    try:
        tree = ast.parse(source, type_comments=True)
        compile(tree, "<original>", "exec", dont_inherit=True)
        build = BUILDERS[rule]
        edits, required_line = build(tree, lines, line, newline)
        for start, end, replacement in sorted(edits, reverse=True):
            raw = raw[:start] + replacement + raw[end:]
        result = raw.decode("utf-8")
        compile(result, "<candidate>", "exec", dont_inherit=True)
        return result, required_line
    except (SyntaxError, RecursionError, OverflowError) as exc:
        raise ValueError("Cannot safely transform this Python source") from exc


def transform(source: str, rule: str, line: int) -> str:
    return plan_transform(source, rule, line)[0]
