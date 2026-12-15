"""Constrained custom-widget interpreters. User code never runs through eval/exec."""

from __future__ import annotations

import ast
import json
import math
import re
import sqlite3
import time
from typing import Any

CUSTOM_OUTPUT_FIELDS = {
    "first_name",
    "last_name",
    "address_1",
    "address_2",
    "city",
    "state",
    "zip",
    "zip_code",
    "dob",
    "last_mailed_date",
    "key_code",
}
SQL_FIELDS = ["record_id", *sorted(CUSTOM_OUTPUT_FIELDS)]
PYTHON_FUNCTIONS = {
    "get",
    "lower",
    "upper",
    "trim",
    "contains",
    "starts_with",
    "ends_with",
    "coalesce",
    "to_string",
    "to_number",
    "length",
}
SQL_FUNCTIONS = {
    "abs",
    "coalesce",
    "ifnull",
    "nullif",
    "lower",
    "upper",
    "trim",
    "ltrim",
    "rtrim",
    "length",
    "substr",
    "replace",
    "round",
    "min",
    "max",
    "avg",
    "count",
    "sum",
    "typeof",
    "like",
}
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


class CustomWidgetValidationError(ValueError):
    pass


def validate_settings_schema(schema: Any, defaults: Any) -> tuple[list[dict], dict]:
    if not isinstance(schema, list) or len(schema) > 30:
        raise CustomWidgetValidationError(
            "Settings schema must be a JSON array with at most 30 fields."
        )
    if not isinstance(defaults, dict):
        raise CustomWidgetValidationError("Default settings must be a JSON object.")
    normalized: list[dict] = []
    seen: set[str] = set()
    allowed_types = {"string", "number", "integer", "boolean", "select"}
    for item in schema:
        if not isinstance(item, dict):
            raise CustomWidgetValidationError("Each settings field must be a JSON object.")
        key, label, field_type = (
            item.get("key"),
            item.get("label"),
            item.get("field_type", "string"),
        )
        if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key) or key in seen:
            raise CustomWidgetValidationError(
                "Settings keys must be unique lowercase letters, numbers, and underscores."
            )
        if (
            not isinstance(label, str)
            or not label.strip()
            or len(label) > 100
            or field_type not in allowed_types
        ):
            raise CustomWidgetValidationError(
                f"Settings field '{key}' needs a label and a supported field_type."
            )
        field = {"key": key, "label": label.strip(), "field_type": field_type}
        if field_type == "select":
            options = item.get("options")
            if (
                not isinstance(options, list)
                or not options
                or len(options) > 100
                or any(not isinstance(value, (str, int, float, bool)) for value in options)
            ):
                raise CustomWidgetValidationError(
                    f"Select field '{key}' needs a non-empty options array."
                )
            field["options"] = options
        for bound in ("min", "max"):
            if bound in item:
                try:
                    parsed = float(item[bound])
                except (ValueError, TypeError):
                    raise CustomWidgetValidationError(
                        f"Setting bound '{bound}' must be numeric."
                    ) from None
                if not math.isfinite(parsed) or abs(parsed) > 10**12:
                    raise CustomWidgetValidationError(
                        f"Setting bound '{bound}' must be finite and within safe numeric limits."
                    )
                field[bound] = parsed
        if field_type == "select" and any(
            isinstance(option, str) and len(option) > 512 for option in field["options"]
        ):
            raise CustomWidgetValidationError(
                f"Select field '{key}' contains an option that is too long."
            )
        seen.add(key)
        normalized.append(field)
    if set(defaults) - seen:
        raise CustomWidgetValidationError(
            "Default settings contain keys missing from the settings schema."
        )
    for field in normalized:
        if field["key"] in defaults:
            _validate_setting_value(field, defaults[field["key"]])
    return normalized, defaults


def validate_settings(schema: list[dict], settings: Any) -> dict:
    if not isinstance(settings, dict):
        raise CustomWidgetValidationError("Widget settings must be a JSON object.")
    fields = {item["key"]: item for item in schema}
    if set(settings) - set(fields):
        raise CustomWidgetValidationError(
            "Widget settings contain fields not defined by this widget."
        )
    for key, value in settings.items():
        _validate_setting_value(fields[key], value)
    return settings


def _validate_setting_value(field: dict, value: Any) -> None:
    field_type = field["field_type"]
    valid = {
        "string": lambda v: isinstance(v, str),
        "number": lambda v: type(v) in (int, float),
        "integer": lambda v: type(v) is int,
        "boolean": lambda v: type(v) is bool,
        "select": lambda v: v in field["options"],
    }[field_type](value)
    if not valid:
        raise CustomWidgetValidationError(
            f"Setting '{field['key']}' does not match its {field_type} field type."
        )
    if type(value) in (int, float):
        if not math.isfinite(value) or abs(value) > 10**12:
            raise CustomWidgetValidationError(
                f"Setting '{field['key']}' is outside safe numeric limits."
            )
        if "min" in field and value < field["min"] or "max" in field and value > field["max"]:
            raise CustomWidgetValidationError(
                f"Setting '{field['key']}' is outside its allowed range."
            )
    if isinstance(value, str) and len(value) > 4096:
        raise CustomWidgetValidationError(f"Setting '{field['key']}' is too long.")


def validate_source(mode: str, source: str, schema: list[dict], defaults: dict) -> None:
    if not isinstance(source, str) or not source.strip() or len(source) > 20000:
        raise CustomWidgetValidationError(
            "Widget code is required and must be at most 20,000 characters."
        )
    validate_settings(schema, defaults)
    if mode == "PYTHON":
        _parse_python(source)
        run_widget(
            mode,
            source,
            [
                {
                    "record_id": "sample-1",
                    "first_name": "Alex",
                    "last_name": "Sample",
                    "address_1": "1 Main St",
                    "city": "Austin",
                    "state": "TX",
                    "zip": "78701",
                }
            ],
            defaults,
        )
    elif mode == "SQL":
        run_widget(
            mode,
            source,
            [
                {
                    "record_id": "sample-1",
                    "first_name": "Alex",
                    "last_name": "Sample",
                    "address_1": "1 Main St",
                    "city": "Austin",
                    "state": "TX",
                    "zip": "78701",
                }
            ],
            defaults,
        )
    elif mode == "JSON":
        _parse_json_rules(source, {field["key"] for field in schema})
        run_widget(
            mode,
            source,
            [
                {
                    "record_id": "sample-1",
                    "first_name": "Alex",
                    "last_name": "Sample",
                    "address_1": "1 Main St",
                    "city": "Austin",
                    "state": "TX",
                    "zip": "78701",
                }
            ],
            defaults,
        )
    else:
        raise CustomWidgetValidationError("Choose PYTHON, SQL, or JSON execution mode.")


def _parse_python(source: str) -> ast.Dict:
    try:
        tree = ast.parse(source, mode="exec")
    except SyntaxError as exc:
        raise CustomWidgetValidationError(
            f"Python syntax error on line {exc.lineno}: {exc.msg}."
        ) from None
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise CustomWidgetValidationError(
            "Python widgets must define exactly one transform(record, settings) function."
        )
    function = tree.body[0]
    if (
        function.name != "transform"
        or [arg.arg for arg in function.args.args] != ["record", "settings"]
        or function.args.vararg
        or function.args.kwarg
        or function.args.posonlyargs
        or function.args.kwonlyargs
        or function.args.defaults
        or function.args.kw_defaults
        or function.decorator_list
        or function.returns
        or any(arg.annotation for arg in function.args.args)
    ):
        raise CustomWidgetValidationError(
            "Define exactly: def transform(record, settings): return {...}"
        )
    body = [
        node
        for node in function.body
        if not (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
    ]
    if (
        len(body) != 1
        or not isinstance(body[0], ast.Return)
        or body[0].value is None
        or not isinstance(body[0].value, ast.Dict)
    ):
        raise CustomWidgetValidationError("transform must return one dictionary of field updates.")
    if sum(1 for _ in ast.walk(body[0].value)) > 512:
        raise CustomWidgetValidationError(
            "Python widget expressions are limited to 512 syntax elements."
        )
    _validate_expression(body[0].value)
    return body[0].value


def _validate_expression(node: ast.AST) -> None:
    allowed = (
        ast.Dict,
        ast.List,
        ast.Tuple,
        ast.Constant,
        ast.Name,
        ast.Subscript,
        ast.BinOp,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Mod,
        ast.UnaryOp,
        ast.USub,
        ast.UAdd,
        ast.Not,
        ast.BoolOp,
        ast.And,
        ast.Or,
        ast.Compare,
        ast.Eq,
        ast.NotEq,
        ast.Lt,
        ast.LtE,
        ast.Gt,
        ast.GtE,
        ast.In,
        ast.NotIn,
        ast.IfExp,
        ast.Call,
        ast.Load,
    )
    if not isinstance(node, allowed):
        raise CustomWidgetValidationError(
            f"Python syntax '{type(node).__name__}' is not allowed in the safe widget expression language."
        )
    if isinstance(node, ast.Name) and node.id not in {
        "record",
        "settings",
        "True",
        "False",
        "None",
        *PYTHON_FUNCTIONS,
    }:
        raise CustomWidgetValidationError(f"Python name '{node.id}' is not allowed.")
    if isinstance(node, ast.Call) and (
        not isinstance(node.func, ast.Name) or node.func.id not in PYTHON_FUNCTIONS or node.keywords
    ):
        raise CustomWidgetValidationError(
            "Python widgets can call only the documented safe helper functions."
        )
    for child in ast.iter_child_nodes(node):
        _validate_expression(child)


def _eval_node(node: ast.AST, record: dict, settings: dict) -> Any:
    if isinstance(node, ast.Constant):
        if (isinstance(node.value, str) and len(node.value) > 4096) or (
            type(node.value) in (int, float) and abs(node.value) > 10**12
        ):
            raise CustomWidgetValidationError(
                "Python widget constants must remain within safe size limits."
            )
        return node.value
    if isinstance(node, ast.Name):
        if node.id == "record":
            return record
        if node.id == "settings":
            return settings
        if node.id in {"True", "False", "None"}:
            return {"True": True, "False": False, "None": None}[node.id]
        raise CustomWidgetValidationError("Unknown expression name.")
    if isinstance(node, ast.Dict):
        return {
            _eval_node(k, record, settings): _eval_node(v, record, settings)
            for k, v in zip(node.keys, node.values)
        }
    if isinstance(node, ast.List):
        return [_eval_node(v, record, settings) for v in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_node(v, record, settings) for v in node.elts)
    if isinstance(node, ast.Subscript):
        return _eval_node(node.value, record, settings)[_eval_node(node.slice, record, settings)]
    if isinstance(node, ast.IfExp):
        return _eval_node(
            node.body if _eval_node(node.test, record, settings) else node.orelse, record, settings
        )
    if isinstance(node, ast.UnaryOp):
        value = _eval_node(node.operand, record, settings)
        return (
            not value
            if isinstance(node.op, ast.Not)
            else -value
            if isinstance(node.op, ast.USub)
            else +value
        )
    if isinstance(node, ast.BoolOp):
        values = [_eval_node(value, record, settings) for value in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.BinOp):
        left, right = (
            _eval_node(node.left, record, settings),
            _eval_node(node.right, record, settings),
        )
        if (
            isinstance(node.op, ast.Mult)
            and isinstance(left, (str, list, tuple))
            and isinstance(right, int)
            and len(left) * max(right, 0) > 4096
        ):
            raise CustomWidgetValidationError(
                "Python widget text/list results are limited to 4,096 items."
            )
        if (
            isinstance(node.op, ast.Mult)
            and isinstance(right, (str, list, tuple))
            and isinstance(left, int)
            and len(right) * max(left, 0) > 4096
        ):
            raise CustomWidgetValidationError(
                "Python widget text/list results are limited to 4,096 items."
            )
        if isinstance(node.op, ast.Add):
            result = left + right
        elif isinstance(node.op, ast.Sub):
            result = left - right
        elif isinstance(node.op, ast.Mult):
            result = left * right
        elif isinstance(node.op, ast.Div):
            result = left / right
        elif isinstance(node.op, ast.Mod):
            result = left % right
        else:
            raise CustomWidgetValidationError("Unsupported Python arithmetic operation.")
        if (isinstance(result, (str, list, tuple)) and len(result) > 4096) or (
            type(result) in (int, float) and abs(result) > 10**12
        ):
            raise CustomWidgetValidationError(
                "Python widget results must remain within safe size limits."
            )
        return result
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, record, settings)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, record, settings)
            ok = (
                left == right
                if isinstance(op, ast.Eq)
                else left != right
                if isinstance(op, ast.NotEq)
                else left < right
                if isinstance(op, ast.Lt)
                else left <= right
                if isinstance(op, ast.LtE)
                else left > right
                if isinstance(op, ast.Gt)
                else left >= right
                if isinstance(op, ast.GtE)
                else left in right
                if isinstance(op, ast.In)
                else left not in right
            )
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        args = [_eval_node(value, record, settings) for value in node.args]
        functions = {
            "get": lambda obj, key, default=None: obj.get(key, default),
            "lower": lambda value: str(value or "").lower(),
            "upper": lambda value: str(value or "").upper(),
            "trim": lambda value: str(value or "").strip(),
            "contains": lambda value, part: str(part).casefold() in str(value or "").casefold(),
            "starts_with": lambda value, prefix: str(value or "")
            .casefold()
            .startswith(str(prefix).casefold()),
            "ends_with": lambda value, suffix: str(value or "")
            .casefold()
            .endswith(str(suffix).casefold()),
            "coalesce": lambda *values: next(
                (value for value in values if value is not None), None
            ),
            "to_string": lambda value: "" if value is None else str(value),
            "to_number": lambda value: float(value) if value not in (None, "") else None,
            "length": lambda value: len(value or ""),
        }
        try:
            return functions[node.func.id](*args)
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise CustomWidgetValidationError(
                f"Python widget expression failed: {type(exc).__name__}."
            ) from None
    raise CustomWidgetValidationError("Unsupported Python widget expression.")


def _parse_json_rules(source: str, setting_keys: set[str] | None = None) -> list[dict]:
    try:
        rules = json.loads(source)
    except json.JSONDecodeError as exc:
        raise CustomWidgetValidationError(
            f"JSON rule error at line {exc.lineno}: {exc.msg}."
        ) from None
    if (
        not isinstance(rules, list)
        or len(rules) > 100
        or any(not isinstance(rule, dict) for rule in rules)
    ):
        raise CustomWidgetValidationError(
            "JSON widgets must be an array of at most 100 rule objects."
        )
    valid_actions = {"set", "uppercase", "lowercase", "trim", "reject_if"}
    for rule in rules:
        action = rule.get("action")
        if action not in valid_actions:
            raise CustomWidgetValidationError(f"Unsupported JSON rule action: {action}.")
        allowed = (
            {"action", "field", "setting", "value"}
            if action == "set"
            else {"action", "field"}
            if action in {"uppercase", "lowercase", "trim"}
            else {"action", "field", "operator", "setting", "value", "reason_code"}
        )
        if set(rule) - allowed:
            raise CustomWidgetValidationError(
                f"JSON rule action '{action}' contains unsupported properties."
            )
        field = rule.get("field")
        if action != "reject_if" and field not in CUSTOM_OUTPUT_FIELDS:
            raise CustomWidgetValidationError("JSON rule uses an unsupported record field.")
        if "setting" in rule and (
            not isinstance(rule["setting"], str)
            or (setting_keys is not None and rule["setting"] not in setting_keys)
        ):
            raise CustomWidgetValidationError(
                "Rule setting must reference a defined widget setting."
            )
        if action == "set" and "setting" not in rule and "value" not in rule:
            raise CustomWidgetValidationError("set needs a value or setting key.")
        if action == "reject_if":
            if field not in CUSTOM_OUTPUT_FIELDS or rule.get("operator") not in {
                "equals",
                "not_equals",
                "in",
                "not_in",
                "blank",
                "not_blank",
                "contains",
                "greater_than",
                "less_than",
            }:
                raise CustomWidgetValidationError("reject_if needs a supported field and operator.")
            if (
                rule["operator"] not in {"blank", "not_blank"}
                and "value" not in rule
                and not isinstance(rule.get("setting"), str)
            ):
                raise CustomWidgetValidationError("reject_if needs a value or setting name.")
            if (
                rule["operator"] in {"in", "not_in"}
                and "value" in rule
                and not isinstance(rule["value"], (list, str))
            ):
                raise CustomWidgetValidationError(
                    "The in/not_in operator requires a list or string value."
                )
            if (
                rule["operator"] in {"greater_than", "less_than"}
                and "value" in rule
                and type(rule["value"]) not in (int, float)
            ):
                raise CustomWidgetValidationError("Numeric comparisons require a numeric value.")
        if "reason_code" in rule and (
            not isinstance(rule["reason_code"], str)
            or not re.fullmatch(r"[A-Z0-9_]{1,64}", rule["reason_code"])
        ):
            raise CustomWidgetValidationError(
                "reason_code must use uppercase letters, numbers, and underscores."
            )
    return rules


def _scalar_map(value: Any) -> dict:
    if not isinstance(value, dict) or set(value) - CUSTOM_OUTPUT_FIELDS - {"status", "reason_code"}:
        raise CustomWidgetValidationError(
            "Widget output must be a dictionary of supported record-field updates."
        )
    if any(
        item is not None and type(item) not in (str, int, float, bool) for item in value.values()
    ):
        raise CustomWidgetValidationError(
            "Widget output values must be text, numbers, booleans, or null."
        )
    if any(isinstance(item, str) and len(item) > 4096 for item in value.values()):
        raise CustomWidgetValidationError(
            "Widget output text values are limited to 4,096 characters."
        )
    if any(type(item) is float and not math.isfinite(item) for item in value.values()):
        raise CustomWidgetValidationError("Widget output numbers must be finite.")
    if "status" in value and value["status"] not in {"PASSED", "REJECTED"}:
        raise CustomWidgetValidationError(
            "Custom widgets may only leave a record passed or reject it."
        )
    if "reason_code" in value and (
        not isinstance(value["reason_code"], str)
        or not re.fullmatch(r"[A-Z0-9_]{1,64}", value["reason_code"])
    ):
        raise CustomWidgetValidationError(
            "reason_code must use uppercase letters, numbers, and underscores."
        )
    return value


def _run_sql(source: str, rows: list[dict]) -> dict[str, dict]:
    if len(rows) > 100000:
        raise CustomWidgetValidationError(
            "SQL custom widgets are limited to 100,000 candidate records per run."
        )
    if not re.match(r"^\s*(SELECT|WITH)\b", source, re.IGNORECASE):
        raise CustomWidgetValidationError(
            "SQL widgets must contain a single read-only SELECT query against the records table."
        )
    connection = sqlite3.connect(":memory:")
    deadline = time.monotonic() + 3.0
    try:
        columns = ", ".join(f'"{field}" TEXT' for field in SQL_FIELDS)
        connection.execute(f"CREATE TABLE records ({columns})")
        connection.executemany(
            f"INSERT INTO records VALUES ({','.join('?' for _ in SQL_FIELDS)})",
            [
                tuple(str(row.get(key)) if row.get(key) is not None else None for key in SQL_FIELDS)
                for row in rows
            ],
        )

        def authorize(action, arg1, arg2, database, source_name):
            if action in {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}:
                return (
                    sqlite3.SQLITE_OK
                    if action == sqlite3.SQLITE_SELECT or (arg1 == "records" and database == "main")
                    else sqlite3.SQLITE_DENY
                )
            if action == sqlite3.SQLITE_FUNCTION:
                # SQLite supplies the function name as the second authorizer argument.
                return (
                    sqlite3.SQLITE_OK
                    if (arg2 or "").lower() in SQL_FUNCTIONS
                    else sqlite3.SQLITE_DENY
                )
            return sqlite3.SQLITE_DENY

        connection.set_authorizer(authorize)
        connection.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
        cursor = connection.execute(source)
        names = [column[0] for column in cursor.description or []]
        if "record_id" not in names or set(names) - set(SQL_FIELDS):
            raise CustomWidgetValidationError(
                "SQL result must include record_id and only supported record fields."
            )
        results: dict[str, dict] = {}
        candidate_ids = {str(row.get("record_id")) for row in rows}
        for row in cursor:
            item = dict(zip(names, row))
            record_id = str(item.pop("record_id"))
            if record_id not in candidate_ids:
                raise CustomWidgetValidationError(
                    "SQL result contains a record_id that was not in the input rows."
                )
            if record_id in results:
                raise CustomWidgetValidationError(
                    "SQL result returned the same record_id more than once."
                )
            results[record_id] = _scalar_map(item)
        return results
    except sqlite3.Error as exc:
        raise CustomWidgetValidationError(
            f"SQL widget failed safely ({type(exc).__name__})."
        ) from None
    finally:
        connection.close()


def run_widget(mode: str, source: str, rows: list[dict], settings: dict) -> dict[str, dict]:
    if len(rows) > 100000:
        raise CustomWidgetValidationError(
            "Python custom widgets are limited to 100,000 candidate records per run."
        )
    results: dict[str, dict] = {}
    if mode == "SQL":
        return _run_sql(source, rows)
    if mode == "PYTHON":
        expression = _parse_python(source)
        for row in rows:
            try:
                value = _eval_node(expression, row, settings)
            except CustomWidgetValidationError:
                raise
            except (
                KeyError,
                TypeError,
                ValueError,
                IndexError,
                ZeroDivisionError,
                OverflowError,
            ) as exc:
                raise CustomWidgetValidationError(
                    f"Python widget expression failed: {type(exc).__name__}."
                ) from None
            results[str(row["record_id"])] = _scalar_map(value)
        return results
    rules = _parse_json_rules(source, set(settings))
    for row in rows:
        updates: dict[str, Any] = {}
        for rule in rules:
            field, action = rule.get("field"), rule["action"]
            current = updates.get(field, row.get(field))
            if action == "set":
                updates[field] = (
                    settings.get(rule["setting"]) if "setting" in rule else rule.get("value")
                )
            elif action == "uppercase":
                updates[field] = str(current or "").upper()
            elif action == "lowercase":
                updates[field] = str(current or "").lower()
            elif action == "trim":
                updates[field] = str(current or "").strip()
            elif action == "reject_if":
                expected = settings.get(rule["setting"]) if "setting" in rule else rule.get("value")
                actual = current
                op = rule["operator"]
                try:
                    if op == "equals":
                        matched = str(actual or "").casefold() == str(expected or "").casefold()
                    elif op == "not_equals":
                        matched = str(actual or "").casefold() != str(expected or "").casefold()
                    elif op in {"in", "not_in"}:
                        if not isinstance(expected, (list, str)):
                            raise CustomWidgetValidationError(
                                "The in/not_in operator requires a list or string setting."
                            )
                        matched = (actual in expected) if op == "in" else (actual not in expected)
                    elif op == "blank":
                        matched = not str(actual or "").strip()
                    elif op == "not_blank":
                        matched = bool(str(actual or "").strip())
                    elif op == "contains":
                        matched = str(expected or "").casefold() in str(actual or "").casefold()
                    elif op == "greater_than":
                        matched = float(actual) > float(expected)
                    else:
                        matched = float(actual) < float(expected)
                except CustomWidgetValidationError:
                    raise
                except (TypeError, ValueError, OverflowError):
                    raise CustomWidgetValidationError(
                        f"JSON rule comparison for '{field}' has incompatible values."
                    ) from None
                if matched:
                    updates.update(
                        status="REJECTED", reason_code=rule.get("reason_code", "CUSTOM_WIDGET_RULE")
                    )
                    break
        results[str(row["record_id"])] = _scalar_map(updates)
    return results
