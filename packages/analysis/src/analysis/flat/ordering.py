"""Private permutations preserve seeded resampling after pseudonymization."""

import hashlib
import json

from .schema import require

FILENAME = "bootstrap_order_private.json"
DIGEST = b"bootstrap_order_sha256"


def digest(data):
    return hashlib.sha256(data).hexdigest().encode()


def ranks(order, cases, clinicians):
    require(
        isinstance(order, dict) and set(order) == {"case_order", "clinician_order"},
        "Invalid private order",
    )
    result = []
    for key, codes in [("case_order", cases), ("clinician_order", clinicians)]:
        values = order[key]
        require(
            isinstance(values, list) and len(values) == len(codes) and set(values) == codes,
            "Invalid private permutation",
        )
        result.append({code: i for i, code in enumerate(values)})
    return tuple(result)


def read_order(path, expected):
    require(path.is_file() and not path.is_symlink(), "Missing or unsafe private order")
    data = path.read_bytes()
    require(digest(data) == expected, "Private order does not match the table")
    return json.loads(data)
