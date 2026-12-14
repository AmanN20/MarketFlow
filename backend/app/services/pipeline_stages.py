"""Business stages and the ordered worker operations each stage runs."""

PIPELINE_STAGES = {
    "Intake": ("INTAKE",),
    "File standardisation": ("FILE_STANDARDISATION",),
    "Validation": ("VALIDATION",),
    "Address hygiene": ("HYGIENE", "CASS"),
    "Post-hygiene audit": ("NCOA", "POST_AUDIT"),
    "Media link": ("MEDIA_LINK",),
    "Universe assembly": ("UNIVERSE",),
    "Member matching": ("MATCH_KEY", "MEMBER_MATCH"),
    "Prospect/member split": ("PROSPECT_SPLIT",),
    "Global drops": ("SUPPRESSION",),
    "State filter": ("STATE_FILTER",),
    "Deduplication": ("DEDUPLICATION",),
    "Client suppression": ("CLIENT_SUPPRESSION",),
    "SD file build": ("SEED_BUILD", "TOLERANCE"),
    "Selection": ("SELECTION", "SPOKEN_KEY"),
    "Output and reporting": ("OUTPUT",),
}
DEFAULT_STEPS = ("INTAKE", "FILE_STANDARDISATION", "VALIDATION", "HYGIENE", "CASS", "NCOA", "MATCH_KEY",
                 "DEDUPLICATION", "SUPPRESSION", "STATE_FILTER", "CLIENT_SUPPRESSION", "SEED_BUILD", "TOLERANCE", "SELECTION", "OUTPUT")
ACTIONS = {"classify", "exclude_members", "exclude_product_owners"}


def ordered_steps(steps):
    enabled = set(DEFAULT_STEPS).union(steps)
    if "UNIVERSE" in enabled:
        enabled.update(("MEMBER_MATCH", "PROSPECT_SPLIT"))
    return [step for group in PIPELINE_STAGES.values() for step in group if step in enabled]


def validate_plan(steps, member_action):
    if list(steps) != ordered_steps(steps):
        raise ValueError("Include all required pipeline stages in order and use each operation once.")
    if "UNIVERSE" in steps and "MEMBER_MATCH" not in steps:
        raise ValueError("Add Member Match after Universe Assembly.")
    if "UNIVERSE" in steps and "PROSPECT_SPLIT" not in steps:
        raise ValueError("Add Prospect/member split after Member Match.")
    if member_action not in ACTIONS:
        raise ValueError("Unknown member eligibility rule.")
