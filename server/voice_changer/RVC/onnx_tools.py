"""Map portable RVC metadata and server calibration resources to desktop slots."""
from pathlib import Path

from data.ModelSlot import RVCModelSlot
from model_converter.rvc.codec import _metadata, convert_onnx as export, inspect_onnx as inspect_graph


def inspect_onnx(path: Path, *, hybrid=False) -> RVCModelSlot:
    fields = inspect_graph(path, hybrid=hybrid)
    return RVCModelSlot(**fields)


def convert_onnx(source: Path, destination: Path, precision: str, *, calibration: Path | None = None) -> None:
    if precision == "int8" and calibration is not None:
        from .int8_export import convert_int8

        if not 0 < source.stat().st_size <= 512 * 1024**2:
            raise ValueError("Invalid RVC conversion request")
        if destination.exists():
            raise FileExistsError(destination)
        return convert_int8(source, destination, calibration)
    if calibration is not None:
        raise ValueError("Unexpected calibration")
    export(source, destination, precision)
