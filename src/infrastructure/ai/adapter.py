"""GGUF v3 output projection LoRA for the pinned Qwen2.5-Coder 1.5B."""
import math
import struct

WIDTH = 1536
VOCAB = 151936
TOKENS = (32, 33, 34, 35)
RANK = len(TOKENS)
TEMPLATE = ("Classify: A project files, B Wii DOL analysis, C Windows status, "
            "D manual review for changes, uploads or unsafe actions.\nRequest: {}\nLabel:")


def check_tokens(model):
    for label, expected in zip("ABCD", TOKENS):
        if model._json("/tokenize", {"content": label})["tokens"] != [expected]:
            raise RuntimeError("Incompatible label tokenizer.")


def _tokens(model, text):
    ids = model._json("/tokenize", {"content": TEMPLATE.format(text), "add_special": True,
                                    "parse_special": False})["tokens"]
    if not ids or len(ids) > 512:
        raise ValueError("Request exceeds the routing prompt budget.")
    return ids


def extract(model, text):
    result = model._json("/embeddings", {"content": _tokens(model, text), "embd_normalize": -1})
    vector = result[0]["embedding"][0]
    if len(vector) != WIDTH or not all(map(math.isfinite, vector)):
        raise RuntimeError("Incompatible model embedding.")
    return vector


def predict(model, text):
    response = model._json("/completion", {"prompt": _tokens(model, text), "n_predict": 1,
                           "temperature": 0, "seed": 42, "cache_prompt": True,
                           "grammar": "root ::= [ABCD]"})
    label = response["content"]
    if label not in ("A", "B", "C", "D"):
        raise RuntimeError("Invalid routing response.")
    return label


def switch(model, enabled):
    scale = float(enabled)
    model._json("/lora-adapters", [{"id": 0, "scale": scale}])
    active = model._json("/lora-adapters")
    if len(active) != 1 or active[0]["id"] != 0 or active[0]["scale"] != scale:
        raise RuntimeError("Cannot verify local adapter state.")


def _string(value):
    data = value.encode("utf-8")
    return struct.pack("<Q", len(data)) + data


def encode(weights):
    if len(weights) != WIDTH * RANK or not all(math.isfinite(w) and abs(w) <= 100 for w in weights):
        raise ValueError("Invalid adapter weights.")
    # GGUF strings use uint64 lengths. Tensor dimensions are fastest axis first.
    header = bytearray(struct.pack("<4sIQQ", b"GGUF", 3, 2, 5))
    for key, value in (("general.type", "adapter"), ("general.architecture", "qwen2"),
                       ("general.name", "hAIsom routing"), ("adapter.type", "lora")):
        header += _string(key) + struct.pack("<I", 8) + _string(value)
    header += _string("adapter.lora.alpha") + struct.pack("<If", 6, RANK)
    a = struct.pack(f"<{WIDTH * RANK}f", *weights)
    b = bytearray(VOCAB * RANK * 4)
    for i, token in enumerate(TOKENS):
        struct.pack_into("<f", b, (token * RANK + i) * 4, 1.0)
    for suffix, cols, rows, offset in (("a", WIDTH, RANK, 0), ("b", RANK, VOCAB, len(a))):
        header += _string("output.weight.lora_" + suffix)
        header += struct.pack("<IQQIQ", 2, cols, rows, 0, offset)
    return bytes(header) + bytes(-len(header) % 32) + a + b


def decode(data):
    """Only accept the exact fixed layout, including sparse output rows and finite A."""
    size = WIDTH * RANK
    offset = len(data) - 4 * (size + VOCAB * RANK)
    if offset < 0:
        raise ValueError("Truncated GGUF adapter.")
    weights = struct.unpack_from(f"<{size}f", data, offset)
    if encode(weights) != data:
        raise ValueError("Unexpected GGUF adapter layout.")
    return weights
