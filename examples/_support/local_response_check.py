#!/usr/bin/env python3
"""Offline author-side check of ONE already-obtained local_process response.
Read bytes from stdin; never launch an adapter, contact a provider, emit a
replacement response or alter a run/Registry. Stdout is a diagnostic, not an
LLM response envelope. Exit 0 exact / 1 noncanonical / 2 invalid contract.
"""
import json
import sys

from cpn.rpnh.response_protocol import (
    LLMResponseProtocolError,
    canonicalize_llm_response_payload,
)


def classify(raw: bytes) -> tuple[int, dict]:
    try:
        canonical = canonicalize_llm_response_payload(raw)
    except (LLMResponseProtocolError, ValueError, TypeError, RecursionError):
        return 2, {
            "status": "invalid_envelope",
            "input_bytes": len(raw),
        }
    if raw != canonical:
        return 1, {
            "status": "valid_envelope_noncanonical_serialization",
            "input_bytes": len(raw),
            "canonical_bytes": len(canonical),
        }
    return 0, {
        "status": "canonical_response_envelope",
        "input_bytes": len(raw),
    }


def main() -> int:
    rc, diagnostic = classify(sys.stdin.buffer.read())
    # Do not disclose response text, arguments, unknown keys or credentials.
    print(json.dumps(diagnostic, sort_keys=True, separators=(",", ":")))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
