from app.services.phase_rules import triggered_rules


def test_rules_use_strict_file_percentage_and_phase():
    rule = {"phase": "after", "field": "state", "condition": "equals", "value": "IL", "threshold": 50, "action": "drop"}
    rows = [{"state": "il"}, {"state": "MA"}]
    assert not list(triggered_rules(rows, [rule], "after"))
    assert not list(triggered_rules(rows, [{**rule, "threshold": 0}], "before"))
    assert list(triggered_rules(rows, [{**rule, "threshold": 49}], "after"))[0][2] == {0}
