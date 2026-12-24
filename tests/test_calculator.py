from src.tools.calculator import calculate


def test_basic_arithmetic():
    assert calculate("(847 * 231) + 1000") == "196657"
    assert calculate("2 ** 10 / 4") == "256.0"
    assert calculate("10 % 3") == "1"


def test_division_by_zero_is_graceful():
    assert calculate("1/0").startswith("Error")


def test_rejects_code_injection():
    # Must NOT execute — returns an error, never runs the import.
    assert calculate('__import__("os").system("echo hi")').startswith("Error")
    assert calculate("foo + 1").startswith("Error")


def test_malformed_expression():
    assert calculate("2 +").startswith("Error")
