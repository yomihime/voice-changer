"""Validate the static S8S8 Conv subset produced by the RVC exporter."""

from collections import defaultdict
import math

import numpy as np
from onnx import TensorProto as T, numpy_helper


def check_qdq(graph, weights):
    producers = {}
    consumers = defaultdict(list)
    pending = set()
    resolved = {}

    def require(condition):
        if not condition:
            raise ValueError("Invalid static INT8 Conv graph")

    for node in graph.node:
        require(len(node.input) <= 128 and len(node.output) <= 128)
        if node.op_type in ("QuantizeLinear", "DequantizeLinear"):
            require(len(node.input) == 3 and len(node.output) == 1)
            pending.add(node.output[0])
        for value in node.input:
            consumers[value].append(node)
        for value in node.output:
            producers[value] = node

    def only_consumer(value, op):
        nodes = consumers[value]
        require(len(nodes) == 1 and nodes[0].op_type == op and nodes[0].input[0] == value)
        return nodes[0]

    def parameter(name, kind, dims):
        tensor = weights.get(name)
        require(tensor is not None and tensor.data_type == kind and tuple(tensor.dims) == dims)
        return numpy_helper.to_array(tensor)

    def params(node, kind, dims):
        scale = parameter(node.input[1], T.FLOAT, dims)
        zero = parameter(node.input[2], kind, dims)
        require(np.isfinite(scale).all() and (scale > 0).all())
        if dims:
            require(not zero.any())
        pending.discard(node.output[0])
        return scale

    def dequantized(value):
        node = producers.get(value)
        require(node is not None and node.op_type == "DequantizeLinear")
        return node

    def activation(dq):
        q = producers.get(dq.input[0])
        require(q is not None and q.op_type == "QuantizeLinear" and not q.attribute and not dq.attribute)
        require(q.input[1:] == dq.input[1:])
        only_consumer(q.output[0], "DequantizeLinear")
        pending.discard(q.output[0])
        return params(dq, T.INT8, ())

    def channel(value, kind):
        dq = dequantized(value)
        require([(a.name, a.i) for a in dq.attribute] == [("axis", 0)])
        tensor = weights.get(dq.input[0])
        require(tensor is not None and tensor.data_type == kind)
        require(len(tensor.dims) == (3 if kind == T.INT8 else 1) and all(0 < d <= 8192 for d in tensor.dims))
        size = math.prod(tensor.dims)
        if tensor.raw_data:
            require(len(tensor.raw_data) == size * (1 if kind == T.INT8 else 4))
        else:
            require(len(tensor.int32_data) == size)
        require(len(consumers[value]) == 1 and consumers[value][0].op_type == "Conv")
        return tensor.name, params(dq, kind, (tensor.dims[0],))

    for node in graph.node:
        if node.op_type != "Conv":
            continue
        require(len(node.input) in (2, 3) and len(node.output) == 1)
        scale = activation(dequantized(node.input[0]))
        name, kernel = channel(node.input[1], T.INT8)
        resolved[node.input[1]] = name
        if len(node.input) == 3:
            _, bias = channel(node.input[2], T.INT32)
            require(bias.shape == kernel.shape and np.allclose(bias, kernel * scale, atol=0))
        q = only_consumer(node.output[0], "QuantizeLinear")
        activation(only_consumer(q.output[0], "DequantizeLinear"))

    # A valid pair elsewhere in the graph cannot authorize unrelated Q/DQ.
    require(resolved and not pending)
    return resolved
