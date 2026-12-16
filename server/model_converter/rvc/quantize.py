"""Static S8S8 calibration from application-supplied feature batches."""
import struct
from pathlib import Path


def read_pcm(path: Path):
    """Accept one bounded RIFF PCM16 stream. Reject inconsistent frame counts."""
    limit = 16 * 1024**2
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if (not 44 <= len(data) <= limit or data[:4] != b"RIFF" or data[8:12] != b"WAVE"
            or int.from_bytes(data[4:8], "little") != len(data) - 8):
        raise ValueError("Invalid calibration WAV")
    offset = 12
    fmt = pcm = None
    for _ in range(128):
        if offset + 8 > len(data):
            break
        tag, size = struct.unpack_from("<4sI", data, offset)
        offset += 8
        end = offset + size
        if end > len(data):
            raise ValueError("Truncated calibration WAV")
        if tag == b"fmt ":
            if fmt is not None or size < 16:
                raise ValueError("Invalid calibration format")
            fmt = struct.unpack_from("<HHIIHH", data, offset)
            code, channels, rate, byte_rate, stride, bits = fmt
            if code == 1 and size != 16 and (size != 18 or data[offset + 16:end] != b"\0\0"):
                raise ValueError("Invalid PCM format length")
            if code == 0xFFFE and size == 40:
                # WAVE_FORMAT_EXTENSIBLE with 16 valid bits and PCM subtype.
                if (data[offset + 16:offset + 20] == b"\x16\x00\x10\x00"
                        and data[offset + 24:end] == bytes.fromhex("0100000000001000800000aa00389b71")):
                    code = 1
            if (code != 1 or channels not in (1, 2) or bits != 16 or stride != channels * 2
                    or not 16000 <= rate <= 96000 or byte_rate != stride * rate):
                raise ValueError("Calibration requires mono/stereo 16-bit PCM at 16–96 kHz")
        elif tag == b"data":
            if fmt is None or pcm is not None or size % stride or not 3 * byte_rate <= size <= 30 * byte_rate:
                raise ValueError("Calibration requires 3–30 seconds of PCM")
            pcm = memoryview(data)[offset:end]
        offset = end + size % 2
    if offset != len(data) or pcm is None:
        raise ValueError("Invalid calibration chunks")
    return pcm, channels, rate


def quantize(source, output, feeds, options):
    import onnxruntime as ort
    from onnxruntime.quantization import CalibrationDataReader, QuantType
    from onnxruntime.quantization.calibrate import MinMaxCalibrater
    from onnxruntime.quantization.qdq_quantizer import QDQQuantizer
    from onnxruntime.quantization.quant_utils import load_model_with_shape_infer

    class Reader(CalibrationDataReader):
        def __init__(self):
            self.inputs = iter(feeds)

        def get_next(self):
            return next(self.inputs, None)

    # The convenience quantize_static API creates a machine-wide thread pool.
    # Use its MinMax + QDQ steps with the desktop's bounded CPU session instead.
    ranges_path = str(source.with_name("ranges.onnx"))
    calibrator = MinMaxCalibrater(source, ["Conv"], augmented_model_path=ranges_path)
    calibrator.augment_graph()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    calibrator.infer_session = ort.InferenceSession(ranges_path, options, providers=["CPUExecutionProvider"])
    calibrator.collect_data(Reader())
    ranges = calibrator.compute_data()
    del calibrator
    # Torch aliases identical parameters through Identity, e.g. zero-initialized
    # coupling layers. ORT needs literal initializers for per-channel weights.
    model = load_model_with_shape_infer(source)
    graph = model.graph
    weights = {w.name: w for w in graph.initializer}
    params = {name for n in graph.node if n.op_type == "Conv" for name in n.input[1:]}
    size = model.ByteSize()
    for node in list(graph.node):
        if node.op_type == "Identity" and node.output[0] in params and node.input[0] in weights:
            original = weights[node.input[0]]
            size += original.ByteSize()
            if size > 512 * 1024**2:
                raise ValueError("Oversized expanded graph")
            copy = graph.initializer.add()
            copy.CopyFrom(original)
            copy.name = node.output[0]
            graph.node.remove(node)
    quantizer = QDQQuantizer(
        model, per_channel=True, reduce_range=False,
        weight_qType=QuantType.QInt8, activation_qType=QuantType.QInt8, tensors_range=ranges,
        nodes_to_quantize=[], nodes_to_exclude=[], op_types_to_quantize=["Conv"], extra_options={},
    )
    quantizer.quantize_model()
    quantizer.model.save_model_to_file(str(output), False)
