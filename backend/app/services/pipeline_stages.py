"""Business stages and the ordered worker operations each stage runs."""

PIPELINE_STAGES = {
    "Intake": ("INTAKE",),
    "File standardisation": ("FILE_STANDARDISATION",),
    "Validation": ("VALIDATION",),
    "Address hygiene": ("HYGIENE", "CASS"),
    "NCOA move update": ("NCOA",),
    "Media link": ("MEDIA_LINK",),
    "Universe assembly": ("UNIVERSE",),
    "Member matching": ("MEMBER_MATCH",),
    "Prospect/member split": ("PROSPECT_SPLIT",),
    "Global drops": ("SUPPRESSION",),
    "State filter": ("STATE_FILTER",),
    "Deduplication": ("DEDUPLICATION",),
    "Client suppression": ("CLIENT_SUPPRESSION",),
    "SD file build": ("SEED_BUILD",),
    "Selection": ("SELECTION",),
    "Spoken key": ("SPOKEN_KEY",),
    "Fulfilment QC": ("FULFILMENT_QC",),
    "Output and reporting": ("OUTPUT",),
}
# Give every newly onboarded partner the same ready-to-configure workflow. A
# partner can still tailor the optional stages in the designer before publish.
DEFAULT_STEPS = (
    "INTAKE", "FILE_STANDARDISATION", "VALIDATION", "HYGIENE", "CASS", "NCOA",
    "MEDIA_LINK", "UNIVERSE", "MEMBER_MATCH", "PROSPECT_SPLIT", "SUPPRESSION", "STATE_FILTER", "DEDUPLICATION",
    "CLIENT_SUPPRESSION", "SEED_BUILD", "SELECTION", "SPOKEN_KEY",
    "FULFILMENT_QC", "OUTPUT",
)
REQUIRED_STEPS = ("INTAKE", "FILE_STANDARDISATION", "VALIDATION", "SUPPRESSION", "SELECTION", "SPOKEN_KEY", "FULFILMENT_QC", "OUTPUT")
ACTIONS = {"classify", "exclude_members", "exclude_product_owners"}


def ordered_steps(steps):
    """Return the saved execution order without silently restoring removed stages."""
    return list(steps)


def validate_plan(steps, member_action, skipped_steps=(), custom_steps=()):
    allowed = {operation for operations in PIPELINE_STAGES.values() for operation in operations} | set(custom_steps)
    if not isinstance(steps, (list, tuple)) or not steps or any(step not in allowed for step in steps):
        raise ValueError("The pipeline must contain supported widgets.")
    if len(set(steps)) != len(steps):
        raise ValueError("A widget can appear only once in the pipeline.")
    if not set(REQUIRED_STEPS).issubset(steps):
        raise ValueError("File Intake, File Standardisation, Validation, Global Drops, Selection, Spoken Key, Fulfilment QC, and Output are required pipeline widgets.")
    if steps[0] != "INTAKE" or steps[-1] != "OUTPUT":
        raise ValueError("File Intake must be first and Output must be last.")
    if len(steps) < 2 or steps[1] != "FILE_STANDARDISATION":
        raise ValueError("File standardisation must be the second pipeline widget, immediately after File Intake.")
    skipped = set(skipped_steps or ())
    if len(skipped) != len(skipped_steps or ()):
        raise ValueError("A widget can be skipped only once.")
    if not skipped.issubset(steps) or skipped.intersection(REQUIRED_STEPS):
        raise ValueError("Only placed optional widgets can be skipped.")
    positions = {step: index for index, step in enumerate(steps)}

    def before(first, second):
        if first in positions and second in positions and positions[first] >= positions[second]:
            raise ValueError(f"{first.replace('_', ' ').title()} must come before {second.replace('_', ' ').title()}.")

    before("INTAKE", "FILE_STANDARDISATION")
    before("HYGIENE", "CASS")
    before("HYGIENE", "NCOA")
    before("CASS", "NCOA")
    before("UNIVERSE", "MEMBER_MATCH")
    before("MEMBER_MATCH", "PROSPECT_SPLIT")
    for pre_selection in ("MEDIA_LINK", "UNIVERSE", "MEMBER_MATCH", "PROSPECT_SPLIT", "SUPPRESSION", "CLIENT_SUPPRESSION", "STATE_FILTER", "DEDUPLICATION", "SEED_BUILD"):
        before(pre_selection, "SELECTION")
    before("SELECTION", "SPOKEN_KEY")
    before("SPOKEN_KEY", "FULFILMENT_QC")
    before("FULFILMENT_QC", "OUTPUT")

    required_dependencies = {
        "CASS": ("HYGIENE",), "NCOA": ("HYGIENE",),
        "PROSPECT_SPLIT": ("MEMBER_MATCH",), "FULFILMENT_QC": ("SPOKEN_KEY",),
    }
    for step in steps:
        if step in skipped:
            continue
        for dependency in required_dependencies.get(step, ()):
            if dependency not in positions:
                raise ValueError(f"Add {dependency.replace('_', ' ').title()} before {step.replace('_', ' ').title()}.")
            if dependency in skipped:
                raise ValueError(f"{step.replace('_', ' ').title()} requires {dependency.replace('_', ' ').title()} to be enabled.")
            before(dependency, step)
    if member_action not in ACTIONS:
        raise ValueError("Unknown member eligibility rule.")
