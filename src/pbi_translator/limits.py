"""Resource limits applied at every untrusted input boundary."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    max_tmdl_files: int = 2_000
    max_tmdl_file_bytes: int = 10 * 1024 * 1024
    max_tmdl_total_bytes: int = 100 * 1024 * 1024
    max_csv_bytes: int = 25 * 1024 * 1024
    max_csv_rows: int = 250_000
    max_csv_columns: int = 256
    max_csv_field_bytes: int = 1 * 1024 * 1024
    max_fabric_rows: int = 250_000
    fabric_batch_size: int = 1_000
    max_generated_bytes: int = 25 * 1024 * 1024
    max_cultures: int = 50

    def validate(self) -> None:
        for name, value in vars(self).items():
            if value <= 0:
                raise ValueError(f"{name} must be a positive integer")
