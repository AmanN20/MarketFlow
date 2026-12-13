"""Business stages and the ordered worker operations each stage runs."""

PIPELINE_STAGES = {
    "Intake": ("INTAKE",),
    "Validation": ("VALIDATION",),
    "Standardisation and hygiene": ("HYGIENE", "CASS"),
    "Change of address": ("NCOA", "POST_AUDIT"),
    "Deduplication": ("MATCH_KEY", "MEDIA_LINK", "UNIVERSE", "DEDUPLICATION"),
    "Suppression": ("MEMBER_MATCH", "STATE_FILTER", "SUPPRESSION"),
    "Error-rate tolerance checks": ("TOLERANCE",),
    "Selection and scoring": ("SEED_BUILD", "SELECTION", "SPOKEN_KEY"),
    "Output and reporting": ("OUTPUT",),
}
DEFAULT_STEPS = ("INTAKE", "VALIDATION", "HYGIENE", "CASS", "NCOA", "MATCH_KEY",
                 "DEDUPLICATION", "SUPPRESSION", "TOLERANCE", "SELECTION", "OUTPUT")
ACTIONS = {"classify", "exclude_members", "exclude_product_owners"}


def ordered_steps(steps):
    enabled = set(DEFAULT_STEPS).union(steps)
    return [step for group in PIPELINE_STAGES.values() for step in group if step in enabled]


def validate_plan(steps, member_action):
    if list(steps) != ordered_steps(steps):
        raise ValueError("Include all nine pipeline stages in order and use each operation once.")
    if "UNIVERSE" in steps and "MEMBER_MATCH" not in steps:
        raise ValueError("Add Member Match after Universe Assembly.")
    if member_action not in ACTIONS:
        raise ValueError("Unknown member eligibility rule.")
