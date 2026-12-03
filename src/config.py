import yaml
from dotenv import load_dotenv

REQUIRED = ["project", "prompt_version", "sending_mode", "date_window", "keywords",
            "sources", "thresholds", "models", "sender", "sending"]
MODES = ("dry_run", "approve_then_send", "full_auto")


def load_config(path="config.yaml"):
    load_dotenv()
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    missing = [k for k in REQUIRED if k not in cfg]
    if missing:
        raise ValueError(f"config.yaml is missing: {missing}")
    if cfg["sending_mode"] not in MODES:
        raise ValueError(f"sending_mode must be one of {MODES}")
    return cfg
