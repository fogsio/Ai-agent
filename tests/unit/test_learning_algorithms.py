"""Unit tests for sanitization, grouped splits, BM25, Bayesian experience learning and encryption."""
from __future__ import annotations

import base64
import os
import stat
from types import SimpleNamespace

import pytest

from backend.core.crypto import CryptoManager, decrypt_with_passphrase, encrypt_export, encrypt_with_passphrase
from backend.core.security import hash_password, needs_rehash, sign_state, verify_password, verify_state
from backend.learning.service import classify_feedback, sanitize_text
from backend.memory.service import bm25_rank
from intelligence.training.data import split_by_group


def test_sanitization_removes_credentials_and_identifiers():
    raw = "email me at alice@example.com password=hunter2 api_key=sk-abcdefghijklmnop and card 4111 1111 1111 1111"
    cleaned, changed = sanitize_text(raw)
    assert changed is True
    assert "alice@example.com" not in cleaned
    assert "hunter2" not in cleaned
    assert "sk-abcdefghijklmnop" not in cleaned
    assert "4111 1111 1111 1111" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned and "[REDACTED]" in cleaned
    clean, unchanged = sanitize_text("calculate 2 + 2")
    assert clean == "calculate 2 + 2" and unchanged is False


def test_grouped_split_prevents_conversation_leakage():
    items = []
    for group in range(20):
        for turn in range(3):
            items.append({"group": f"conversation:{group}", "input": f"q{group}-{turn}", "output": "a"})
    train, val, test = split_by_group(items)
    assert train and val and test
    train_groups = {x["group"] for x in train}
    val_groups = {x["group"] for x in val}
    test_groups = {x["group"] for x in test}
    assert not (train_groups & val_groups)
    assert not (train_groups & test_groups)
    assert not (val_groups & test_groups)
    assert len(train) + len(val) + len(test) == len(items)


def test_bm25_ranking_prefers_relevant_private_memory():
    docs = [
        ("m1", "My favorite editor is Vim and I use it for Python."),
        ("m2", "The release review is on Friday afternoon."),
        ("m3", "I prefer concise answers for arithmetic questions."),
        ("m4", "Project Atlas uses a blue theme."),
    ]
    ranked = bm25_rank("what is my favorite editor", docs, limit=2)
    assert ranked[0][0] == "m1"
    assert bm25_rank("nonexistent zebra", docs) == []


def test_crypto_authenticated_encryption_and_key_rotation():
    old_key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    new_key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    old_manager = CryptoManager(SimpleNamespace(data_encryption_key=old_key, previous_data_encryption_keys=[]))
    token = old_manager.encrypt("private conversation text")
    assert b"private conversation text" not in token
    # Wrong key cannot decrypt or tamper without detection.
    wrong = CryptoManager(SimpleNamespace(data_encryption_key=new_key, previous_data_encryption_keys=[]))
    with pytest.raises(ValueError):
        wrong.decrypt(token)
    rotated = CryptoManager(SimpleNamespace(data_encryption_key=new_key, previous_data_encryption_keys=[old_key]))
    assert rotated.decrypt(token) == "private conversation text"
    tampered = bytearray(token)
    tampered[-1] ^= 1
    with pytest.raises(ValueError):
        rotated.decrypt(bytes(tampered))
    # Re-encryption with the new key removes dependence on the old key.
    new_token = rotated.encrypt(rotated.decrypt(token))
    assert wrong.decrypt(new_token) == "private conversation text"
    with pytest.raises(ValueError):
        wrong.decrypt(token)


def test_passphrase_export_encryption_roundtrip_and_wrong_passphrase():
    plaintext = b'{"conversations": [{"title": "secret"}]}'
    package = encrypt_with_passphrase(plaintext, "a-very-long-passphrase")
    assert b"secret" not in base64.b64decode(package["ciphertext"])
    assert decrypt_with_passphrase(package, "a-very-long-passphrase") == plaintext
    with pytest.raises(Exception):
        decrypt_with_passphrase(package, "wrong-passphrase")
    raw, mode = encrypt_export(plaintext, "another-long-passphrase")
    assert mode == "passphrase" and raw.startswith(b"{")


def test_password_hashing_and_signed_state():
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("$argon2id$")
    assert "StrongPass123!" not in hashed
    assert verify_password("StrongPass123!", hashed)
    assert not verify_password("WrongPass123!", hashed)
    assert not verify_password("anything", None)
    assert isinstance(needs_rehash(hashed), bool)
    state = sign_state({"nonce": "abc"}, max_age=60)
    assert verify_state(state)["nonce"] == "abc"
    assert verify_state(state + "tamper") is None
    assert verify_state("garbage") is None
