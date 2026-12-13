from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class PhaseRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phase: Literal["before", "after"]
    field: Literal["first_name", "last_name", "city", "address_1", "state", "zip", "dob"]
    condition: Literal["blank", "equals"]
    value: str = Field(default="", max_length=255)
    threshold: float = Field(ge=0, le=100)
    action: Literal["drop", "alert"]


phase_rules = TypeAdapter(list[PhaseRule])


def triggered_rules(rows, rules, phase):
    if not rows:
        return
    for index, rule in enumerate(phase_rules.validate_python(rules), 1):
        if rule.phase != phase:
            continue
        value = "" if rule.condition == "blank" else rule.value.strip().casefold()
        matches = {i for i, row in enumerate(rows) if str(row.get(rule.field) or "").strip().casefold() == value}
        if 100 * len(matches) > rule.threshold * len(rows):
            yield index, rule, matches
