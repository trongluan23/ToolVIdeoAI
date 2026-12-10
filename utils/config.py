from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Limits:
    max_bytes: int = 10 * 1024**3
    max_duration: int = 4 * 3600
    min_free_bytes: int = 512 * 1024**2
    timeout: int = 1800

    def __post_init__(self):
        if any(type(v) is not int or v <= 0 for v in asdict(self).values()):
            raise ValueError("Các giới hạn phải là số nguyên dương.")
