"""User-facing exports, separate from canonical job checkpoints."""
from pathlib import Path


def output_directory(config, category):
    if category not in ("videos", "transcripts", "audio", "previews", "seo"):
        raise ValueError("Unknown output category")
    directory = Path(config["output_dir"]) / category
    directory.mkdir(parents=True, exist_ok=True)
    return directory
