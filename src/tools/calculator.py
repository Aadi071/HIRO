"""A safe arithmetic evaluator used as the agent's first tool.

We deliberately do NOT use Python's built-in eval() — that would let the model
run arbitrary code (imports, attribute access, __builtins__ tricks). Instead we
parse the expression into an AST and walk only a whitelist of node types. This
is the same "never trust model input" principle that the Docker sandbox enforces
for the code-execution tool on Day 3, just scaled down to arithmetic.
"""
import ast
import operator

# Whitelisted binary and unary operators.
_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class CalculatorError(Exception):
    """Raised for any disallowed or malformed expression."""


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)

    # Numeric literal, e.g. 42 or 3.14
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        raise CalculatorError(f"Unsupported constant: {node.value!r}")

    # Binary op, e.g. a + b
    if isinstance(node, ast.BinOp):
        op = _BINARY_OPS.get(type(node.op))
        if op is None:
            raise CalculatorError(f"Unsupported operator: {type(node.op).__name__}")
        return op(_eval_node(node.left), _eval_node(node.right))

    # Unary op, e.g. -a
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise CalculatorError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op(_eval_node(node.operand))

    raise CalculatorError(f"Disallowed expression element: {type(node).__name__}")


def calculate(expression: str) -> str:
    """Evaluate an arithmetic expression and return the result as a string.

    Returns a human-readable error string (not an exception) so the agent loop
    can hand it straight back to the model as a tool_result.
    """
    try:
        tree = ast.parse(expression, mode="eval")
        result = _eval_node(tree)
        return str(result)
    except CalculatorError as e:
        return f"Error: {e}"
    except ZeroDivisionError:
        return "Error: division by zero"
    except SyntaxError:
        return f"Error: could not parse expression: {expression!r}"
    except Exception as e:  # last-resort catch so a tool never crashes the loop
        return f"Error: {e}"
