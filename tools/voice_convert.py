"""Convert a Piper voice for sherpa-onnx. Build/setup time only: needs the onnx package, so it
runs in the voice venv (.venv-voice) or a build venv, never in the race engineer itself.

    python tools/voice_convert.py <piper .onnx> <piper .onnx.json> <output .onnx> <output tokens.txt>

It does what sherpa-onnx's own scripts/piper/add_meta_data.py does (tokens.txt from the
phoneme_id_map, the metadata sherpa-onnx reads), and one thing more. Piper 1.5 voices such as the
current en_GB-vctk-medium are trained with "vowel clusters": a diphthong that espeak-ng writes as
two symbols ("a" then "ɪ") is one phoneme id ("aɪ" -> 161). sherpa-onnx 1.13.8 looks phonemes up
one symbol at a time and cannot read a two-symbol token, so it would feed the voice "a", "ɪ"
separately, which it was not trained on. So a few operators are put in front of the model that
merge the pair in the id sequence, exactly as Piper 1.5 merges it before adding the pads:
    ... A, pad, B, pad ...   ->   ... C, pad ...      (A, B the two halves, C the cluster's id)
The model's inputs (input, input_lengths, scales, sid) keep their names and order.
"""
from __future__ import annotations

import json
import sys

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

PAD, BOS, EOS = "_", "^", "$"
BIG = np.iinfo(np.int64).max


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def tokens_text(config: dict) -> str:
    """tokens.txt as sherpa-onnx's add_meta_data.py writes it: one "symbol id" per line, no newline
    symbol, and no multi-symbol keys (the vowel clusters; sherpa-onnx 1.13.8 stops on them)."""
    lines = []
    for s, ids in config["phoneme_id_map"].items():
        if s == "\n" or len(s) > 1:
            continue
        lines.append(f"{s} {ids[0] if isinstance(ids, list) else ids}")
    return "\n".join(lines) + "\n"


def cluster_triples(config: dict) -> list[tuple[int, int, int]]:
    """(first half id, second half id, cluster id) for every two-symbol vowel cluster in the map."""
    id_map = config["phoneme_id_map"]
    out = []
    for parts in config.get("vowel_clusters") or []:
        key = "".join(parts)
        if len(parts) != 2 or key not in id_map:
            if key in id_map:
                raise ValueError(f"vowel cluster {key!r} has {len(parts)} parts: only pairs are handled")
            continue
        if parts[0] not in id_map or parts[1] not in id_map:
            raise ValueError(f"vowel cluster {key!r}: a half is missing from the phoneme map")
        out.append((id_map[parts[0]][0], id_map[parts[1]][0], id_map[key][0]))
    return out


def merge_nodes(triples, pad_id: int, x_in: str = "input", len_in: str = "input_lengths",
                x_out: str = "input__merged", len_out: str = "input_lengths__merged"):
    """The nodes and constants that merge the clusters in a [1, T] id sequence (batch of one)."""
    p = "vc__"
    inits = [
        numpy_helper.from_array(np.array([-1], np.int64), p + "flat"),
        numpy_helper.from_array(np.array([1, -1], np.int64), p + "batch1"),
        numpy_helper.from_array(np.array([-1, -1], np.int64), p + "tail"),
        numpy_helper.from_array(np.array([0], np.int64), p + "zero"),
        numpy_helper.from_array(np.array([1], np.int64), p + "one"),
        numpy_helper.from_array(np.array([2], np.int64), p + "two"),
        numpy_helper.from_array(np.array([-1], np.int64), p + "m1"),
        numpy_helper.from_array(np.array([-2], np.int64), p + "m2"),
        numpy_helper.from_array(np.array([BIG], np.int64), p + "big"),
        numpy_helper.from_array(np.array([0], np.int64), p + "axis0"),
        numpy_helper.from_array(np.array(pad_id, np.int64), p + "pad"),
        numpy_helper.from_array(np.array([False]), p + "f1"),
        numpy_helper.from_array(np.array([False, False]), p + "f2"),
    ]
    n = [
        helper.make_node("Reshape", [x_in, p + "flat"], [p + "x"]),
        helper.make_node("Concat", [p + "x", p + "tail"], [p + "xp"], axis=0),
        helper.make_node("Slice", [p + "xp", p + "one", p + "m1", p + "axis0"], [p + "x1"]),   # x[i+1]
        helper.make_node("Slice", [p + "xp", p + "two", p + "big", p + "axis0"], [p + "x2"]),  # x[i+2]
        helper.make_node("Equal", [p + "x1", p + "pad"], [p + "padnext"]),
    ]
    start, merged = None, p + "x"
    for k, (a, b, c) in enumerate(triples):
        inits += [numpy_helper.from_array(np.array(a, np.int64), f"{p}a{k}"),
                  numpy_helper.from_array(np.array(b, np.int64), f"{p}b{k}"),
                  numpy_helper.from_array(np.array(c, np.int64), f"{p}c{k}")]
        n += [helper.make_node("Equal", [p + "x", f"{p}a{k}"], [f"{p}ea{k}"]),
              helper.make_node("Equal", [p + "x2", f"{p}b{k}"], [f"{p}eb{k}"]),
              helper.make_node("And", [f"{p}ea{k}", f"{p}eb{k}"], [f"{p}ab{k}"]),
              helper.make_node("And", [f"{p}ab{k}", p + "padnext"], [f"{p}mask{k}"]),
              helper.make_node("Where", [f"{p}mask{k}", f"{p}c{k}", merged], [f"{p}w{k}"])]
        merged = f"{p}w{k}"
        if start is None:
            start = f"{p}mask{k}"
        else:
            n.append(helper.make_node("Or", [start, f"{p}mask{k}"], [f"{p}any{k}"]))
            start = f"{p}any{k}"
    if start is None:
        raise ValueError("no vowel clusters to merge")
    n += [
        helper.make_node("Concat", [p + "f1", start], [p + "s1p"], axis=0),
        helper.make_node("Slice", [p + "s1p", p + "zero", p + "m1", p + "axis0"], [p + "s1"]),  # start[i-1]
        helper.make_node("Concat", [p + "f2", start], [p + "s2p"], axis=0),
        helper.make_node("Slice", [p + "s2p", p + "zero", p + "m2", p + "axis0"], [p + "s2"]),  # start[i-2]
        helper.make_node("Or", [p + "s1", p + "s2"], [p + "drop"]),
        helper.make_node("Not", [p + "drop"], [p + "keep"]),
        helper.make_node("Compress", [merged, p + "keep"], [p + "y"], axis=0),
        helper.make_node("Reshape", [p + "y", p + "batch1"], [x_out]),
        helper.make_node("Cast", [p + "drop"], [p + "dropi"], to=TensorProto.INT64),
        helper.make_node("ReduceSum", [p + "dropi", p + "axis0"], [p + "ndrop"], keepdims=1),
        helper.make_node("Sub", [len_in, p + "ndrop"], [len_out]),
    ]
    return n, inits


def merge_model(triples, pad_id: int, opset: int = 15) -> onnx.ModelProto:
    """The merge on its own, as a model (for checking it with onnx's reference evaluator)."""
    nodes, inits = merge_nodes(triples, pad_id)
    graph = helper.make_graph(
        nodes, "vowel_clusters",
        [helper.make_tensor_value_info("input", TensorProto.INT64, [1, None]),
         helper.make_tensor_value_info("input_lengths", TensorProto.INT64, [1])],
        [helper.make_tensor_value_info("input__merged", TensorProto.INT64, [1, None]),
         helper.make_tensor_value_info("input_lengths__merged", TensorProto.INT64, [1])],
        initializer=inits)
    return helper.make_model(graph, opset_imports=[helper.make_opsetid("", opset)])


def reference_ids(config: dict, phonemes: list[str]) -> list[int]:
    """Piper 1.5's own ids for a list of single symbols: clusters merged first, then BOS, pads, EOS."""
    clusters = {tuple(c) for c in config.get("vowel_clusters") or [] if "".join(c) in config["phoneme_id_map"]}
    merged, i = [], 0
    while i < len(phonemes):
        if tuple(phonemes[i:i + 2]) in clusters:
            merged.append(phonemes[i] + phonemes[i + 1])
            i += 2
        else:
            merged.append(phonemes[i])
            i += 1
    m = config["phoneme_id_map"]
    ids = [m[BOS][0], m[PAD][0]]
    for ph in merged:
        ids += [m[ph][0], m[PAD][0]]
    return ids + [m[EOS][0]]


def sherpa_ids(config: dict, phonemes: list[str]) -> list[int]:
    """The ids sherpa-onnx makes from the same symbols, one at a time (no clusters)."""
    m = config["phoneme_id_map"]
    ids = [m[BOS][0], m[PAD][0]]
    for ph in phonemes:
        ids += [m[ph][0], m[PAD][0]]
    return ids + [m[EOS][0]]


def convert(src_onnx: str, src_json: str, dst_onnx: str, dst_tokens: str) -> dict:
    config = load_config(src_json)
    with open(dst_tokens, "w", encoding="utf-8", newline="\n") as f:
        f.write(tokens_text(config))
    model = onnx.load(src_onnx)
    names = [i.name for i in model.graph.input]
    if names[:2] != ["input", "input_lengths"]:
        raise ValueError(f"unexpected model inputs {names}")
    triples = cluster_triples(config)
    if triples:
        opset = next(o.version for o in model.opset_import if o.domain in ("", "ai.onnx"))
        if opset < 13:
            raise ValueError(f"opset {opset}: the merge needs 13 or later")
        for node in model.graph.node:
            for j, name in enumerate(node.input):
                if name == "input":
                    node.input[j] = "input__merged"
                elif name == "input_lengths":
                    node.input[j] = "input_lengths__merged"
        nodes, inits = merge_nodes(triples, config["phoneme_id_map"][PAD][0])
        old = list(model.graph.node)
        del model.graph.node[:]
        model.graph.node.extend(nodes + old)
        model.graph.initializer.extend(inits)
    rate = config["audio"]["sample_rate"]
    meta = {
        "model_type": "vits",
        "comment": "piper",                 # sherpa-onnx: "must be piper for models from piper"
        "language": config["language"]["name_english"],
        "voice": config["espeak"]["voice"],
        "version": 1,
        "has_espeak": 1,
        "has_g2pw": 0,
        "n_speakers": config["num_speakers"],
        "sample_rate": 22050 if rate == 22500 else rate,
        "race_engineer_vowel_clusters": len(triples),
    }
    del model.metadata_props[:]
    for k, v in meta.items():
        model.metadata_props.add(key=k, value=str(v))
    onnx.checker.check_model(model)
    onnx.save(model, dst_onnx)
    return {"clusters": triples, "meta": meta}


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    info = convert(*sys.argv[1:])
    print(json.dumps(info))
