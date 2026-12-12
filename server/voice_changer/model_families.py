"""Desktop library adapters. Register only families with a validated import path."""

from pathlib import Path
from typing import Protocol

from data.ModelSlot import ModelSlot
from voice_changer import beatrice_library as beatrice
from voice_changer.RVC import library_files as rvc


class ModelFamily(Protocol):
    formats: tuple[str, ...]

    def describe(self, params: dict, indexed: bool, backend: str) -> dict: ...
    def inspect_model(self, path: Path) -> ModelSlot: ...
    def inspect_retrieval(self, path: Path, model: ModelSlot) -> None: ...
    def convert(self, source: Path, destination: Path, precision: str, params: dict,
                calibration: Path | None = None) -> ModelSlot: ...


FAMILIES: dict[str, ModelFamily] = {"RVC": rvc, "BeatriceV2": beatrice}


def model_formats():
    return {name: list(adapter.formats) for name, adapter in FAMILIES.items()
            if adapter is not beatrice or beatrice.available()}
