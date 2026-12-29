"""Editorial content for the argparse help renderer."""


GROUPS = (
    ("GETTING STARTED", ("studio", "doctor")),
    ("DATA", ("data", "instruments")),
    ("RESEARCH", ("run", "research", "template", "env", "practice")),
    ("OPERATIONS & SYSTEM", ("engine", "config")),
)

COMMAND_GROUPS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {}

SUMMARIES = {
    "studio": "Open the local browser workspace for historical data and research.",
    "doctor": "Check that this computer is ready.",
    "data": "Add, list and check your datasets.",
    "instruments": "One list of everything that can be traded, with its details.",
    "practice": "Suggest cards to Practice. It cannot answer, grade or keep one.",
    "run": "Run a program of a research project and keep the run.",
    "engine": "Build managed Rust engines and inspect their runtime settings.",
    "config": "Inspect effective Forge application settings.",
    "engine status": "Show managed binaries and their installation status.",
    "engine build": "Compile and install managed Engine binaries.",
}

for entity, label in (
    ("exchange", "exchange"),
    ("instrument", "instrument"),
    ("specs", "historical specification"),
):
    SUMMARIES.update(
        {
            f"catalog {entity}": f"Manage {label} declarations.",
            f"catalog {entity} add": f"Register {label} metadata.",
            f"catalog {entity} list": f"List registered {label} records.",
            f"catalog {entity} show": f"Inspect registered {label} metadata.",
            f"catalog {entity} validate": f"Validate a declaration file for {label} metadata.",
        }
    )

EXAMPLES = {
    "practice": ("ft practice guide", "ft practice today", "ft practice suggest cards.json"),
    "env": ("ft env list", "ft env create signals --python 3.13", "ft env packages signals"),
    "template": ("ft template list", "ft template show exploration"),
    "research": (
        "ft research init liquidity",
        "ft research notebook liquidity exploration",
        "ft research open liquidity",
    ),
    "": ("ft studio", "ft doctor", "ft data list"),
    "engine": (
        "ft engine status",
        "ft engine runtime normalize",
        "ft engine runtime merge",
        "ft engine runtime pipeline",
        "ft engine build --dry-run",
    ),
    "engine build": (
        "ft engine build normalize --dry-run",
        "ft engine build merge --offline --dry-run",
    ),
    "engine runtime": ("ft engine runtime convert", "ft --json engine runtime pipeline"),
    "config": ("ft config show", "ft --json config show"),
    "data": (
        "ft data add recording.csv --name mine/btc/trades --type trades --source mine",
        "ft data list",
        "ft data check --full",
    ),
    "instruments": ("ft instruments refresh bybit", "ft instruments list --search BTC"),
    "run": (
        "ft run",
        "ft run momentum-fast",
        "ft run momentum-fast --project liquidity --json",
    ),
}

NOTES = {
    "engine build": "Dry runs show the proposed build and its prerequisites without installing a binary.",
}

RELATED = {
    "engine": ("build", "runtime"),
    "data": ("add", "list", "check"),
    "instruments": ("list", "show"),
}


DOCUMENTATION: dict[str, str] = {}
