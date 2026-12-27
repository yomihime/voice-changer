"""Convert a local RVC checkpoint to a validated FP32 ONNX file on CPU."""
import argparse
from pathlib import Path
import shutil
import tempfile


def convert(source: Path, destination: Path, *, standard=False, portable=False):
    if source.suffix.lower() != ".pth" or destination.suffix.lower() != ".onnx":
        raise ValueError("Use a .pth input and a new .onnx output")
    if destination.exists():
        raise FileExistsError(destination)
    from .rvc.codec import convert_onnx, inspect_onnx

    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        graph = Path(tmp) / "rvc.onnx"
        print("1/3  RVC -> FP32 ONNX (CPU)", flush=True)
        if portable:
            if standard:
                raise ValueError("Portable conversion requires Hybrid streaming output")
            from .rvc.portable import export
            export(source, graph)
            print("2/3  Checking portable Hybrid graph", flush=True)
            inspect_onnx(graph, hybrid=True)
        else:
            convert_onnx(source, graph, "fp32")
            slot = inspect_onnx(graph)
        if not standard and not portable:
            from .rvc.stream_graph import prepare_stream_graph as prepare
            if not (slot["f0"] and slot["embChannels"] == 768 and slot["samplingRate"] in (40000, 48000)):
                raise ValueError("Hybrid needs RVC v2, F0, 40 or 48 kHz. Use --standard for a regular RVC export.")
            print("2/3  Hybrid streaming inputs", flush=True)
            prepared = Path(tmp) / "hybrid.onnx"
            prepare(graph, prepared)
            graph = prepared
            inspect_onnx(graph, hybrid=True)
        print("3/3  Saving validated ONNX", flush=True)
        # A competing export must never replace an existing model.
        with graph.open("rb") as src, destination.open("xb") as dst:
            try:
                shutil.copyfileobj(src, dst)
                dst.flush()
            except BaseException:
                dst.close()
                destination.unlink(missing_ok=True)
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    # Older packages can still carry the reference converter alone.
    parser.set_defaults(portable=False)
    if Path(__file__).with_name("rvc").joinpath("rvc48.z").is_file():
        mode.add_argument("--portable", action="store_true", help="Build a 32/40/48 kHz RVC v2 F0 Hybrid graph without torch")
    mode.add_argument("--standard", action="store_true", help="Export standard RVC instead of Hybrid")
    args = parser.parse_args()
    out = args.destination or args.source.with_suffix(".onnx" if args.standard else ".hybrid.onnx")
    try:
        convert(args.source, out, standard=args.standard, portable=args.portable)
    except Exception as exc:
        parser.exit(1, f"{type(exc).__name__}: {exc}\n")
    print(out)


if __name__ == "__main__":
    main()
