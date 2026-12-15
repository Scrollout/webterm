#!/usr/bin/env python3
"""Seal and unseal private QA detail (spec 001, FR-038, FR-039).

The repository is public: DAST reports and the fuzz corpus must never reach an
artifact, cache or log in plaintext. This tool encrypts them first.

- Key: QA_CORPUS_KEY, base64 of 32 random bytes (a CI secret, optional locally).
- Per-purpose key: HKDF-SHA256(key, info=<label>), label `qa-corpus` or `qa-dast`,
  so one leaked derived key does not open the other kind of detail.
- Cipher: AES-256-GCM, random 96-bit nonce, the header as associated data.
- Header: b"QASEAL1" | key id (8 ASCII hex chars: SHA-256 of the raw key) | nonce.
  The key id tells which key sealed a file, so a rotated key fails clearly.

usage:
  seal.py seal   --label qa-dast   [IN|- [OUT|-]]
  seal.py unseal --label qa-dast   [IN|- [OUT|-]]
  seal.py --self-test

Exit codes: 0 ok · 1 bad or tampered input, wrong key · 2 no key or no
`cryptography`. There is no plaintext fallback.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import os
import sys

MAGIC = b"QASEAL1"
LABELS = ("qa-corpus", "qa-dast")
KEYID_LEN = 8
NONCE_LEN = 12
HEADER_LEN = len(MAGIC) + KEYID_LEN + NONCE_LEN

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
except ImportError:  # pragma: no cover - environment check
    AESGCM = None


class SealError(Exception):
    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def raw_key(env=None) -> bytes:
    env = os.environ if env is None else env
    b64 = env.get("QA_CORPUS_KEY", "").strip()
    if not b64:
        raise SealError("QA_CORPUS_KEY is not set; nothing is written in plaintext. "
                        "Create one with: python3 -c \"import os,base64;"
                        "print(base64.b64encode(os.urandom(32)).decode())\"", 2)
    try:
        key = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise SealError("QA_CORPUS_KEY is not valid base64", 2) from None
    if len(key) != 32:
        raise SealError("QA_CORPUS_KEY must decode to 32 bytes", 2)
    return key


def key_id(key: bytes) -> bytes:
    return hashlib.sha256(key).hexdigest()[:KEYID_LEN].encode("ascii")


def _derive(key: bytes, label: str) -> bytes:
    if label not in LABELS:
        raise SealError(f"label must be one of {', '.join(LABELS)}", 2)
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=label.encode("ascii")).derive(key)


def seal(data: bytes, label: str, key: bytes) -> bytes:
    nonce = os.urandom(NONCE_LEN)
    header = MAGIC + key_id(key) + nonce
    return header + AESGCM(_derive(key, label)).encrypt(nonce, data, header)


def unseal(blob: bytes, label: str, key: bytes) -> bytes:
    if len(blob) < HEADER_LEN + 16 or not blob.startswith(MAGIC):
        raise SealError("input is not a QASEAL1 file")
    kid = blob[len(MAGIC):len(MAGIC) + KEYID_LEN]
    if kid != key_id(key):
        raise SealError(f"sealed with key id {kid.decode('ascii', 'replace')}, "
                        f"current key id is {key_id(key).decode()}")
    header, body = blob[:HEADER_LEN], blob[HEADER_LEN:]
    nonce = header[len(MAGIC) + KEYID_LEN:]
    try:
        return AESGCM(_derive(key, label)).decrypt(nonce, body, header)
    except InvalidTag:
        raise SealError("authentication failed: wrong label, wrong key or tampered file") from None


def self_test() -> None:
    key = os.urandom(32)
    data = os.urandom(4096) + b"finding detail"
    for label in LABELS:
        blob = seal(data, label, key)
        assert blob[:len(MAGIC)] == MAGIC and data not in blob
        assert unseal(blob, label, key) == data, "round trip"
        assert seal(data, label, key) != blob, "nonce must be random"
        bad = []
        flipped = bytearray(blob); flipped[-1] ^= 1; bad.append(bytes(flipped))      # body
        flipped = bytearray(blob); flipped[len(MAGIC) + KEYID_LEN] ^= 1; bad.append(bytes(flipped))  # nonce
        bad.append(blob[:-1])                                                         # truncated
        for b in bad:
            try:
                unseal(b, label, key)
            except SealError:
                continue
            raise AssertionError("tampering not detected")
        other = "qa-dast" if label == "qa-corpus" else "qa-corpus"
        for wrong_label, wrong_key in ((other, key), (label, os.urandom(32))):
            try:
                unseal(blob, wrong_label, wrong_key)
            except SealError:
                continue
            raise AssertionError("wrong label or key accepted")
    for env in ({}, {"QA_CORPUS_KEY": "not base64!"},
                {"QA_CORPUS_KEY": base64.b64encode(b"short").decode()}):
        try:
            raw_key(env)
        except SealError as e:
            assert e.code == 2
            continue
        raise AssertionError("bad key accepted")


def _read(path):
    if path in (None, "-"):
        return sys.stdin.buffer.read()
    with open(path, "rb") as f:
        return f.read()


def _write(path, data):
    if path in (None, "-"):
        sys.stdout.buffer.write(data)
        return
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Seal or unseal private QA detail.")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("op", nargs="?", choices=("seal", "unseal"))
    ap.add_argument("src", nargs="?")
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--label", choices=LABELS)
    a = ap.parse_args(argv)
    if AESGCM is None:
        print("seal: the `cryptography` package is missing. "
              "Install gateway/requirements.txt in this Python.", file=sys.stderr)
        return 2
    try:
        if a.self_test:
            self_test()
            print("seal: self-test ok (round trip, tamper, wrong key, wrong label, bad key)")
            return 0
        if not a.op or not a.label:
            ap.error("give seal|unseal and --label, or --self-test")
        key = raw_key()
        data = _read(a.src)
        _write(a.dst, seal(data, a.label, key) if a.op == "seal" else unseal(data, a.label, key))
        return 0
    except SealError as e:
        print(f"seal: {e}", file=sys.stderr)
        return e.code
    except AssertionError as e:
        print(f"seal: self-test FAILED: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"seal: {e.strerror}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
