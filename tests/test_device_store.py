"""Device inventory storage and DPAPI credential encryption tests."""

from __future__ import annotations

import base64
import json
import sys
import threading
import time
from dataclasses import replace

import pytest

import bpi_vif_manager.webapp.devices as devices_mod
import bpi_vif_manager.webapp.secrets as secrets_mod
from bpi_vif_manager.webapp.devices import DeviceRecord, DeviceStore, DeviceStoreError
from bpi_vif_manager.webapp.jobs import UserError
from bpi_vif_manager.webapp.secrets import SecretsError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")


def make_store(tmp_path) -> DeviceStore:
    return DeviceStore(path=tmp_path / "devices.json")


def test_add_persists_across_reload(tmp_path):
    rec = make_store(tmp_path).add("192.168.199.1", "root", "s3cret", name="lab-1")
    again = make_store(tmp_path).get(rec.id)
    assert again is not None and again.host == "192.168.199.1" and again.name == "lab-1"
    assert make_store(tmp_path).password_of(again) == "s3cret"


def test_password_is_not_plaintext_on_disk(tmp_path):
    make_store(tmp_path).add("192.168.199.1", "root", "s3cret")
    assert "s3cret" not in (tmp_path / "devices.json").read_text(encoding="utf-8")


def test_duplicate_host_rejected(tmp_path):
    store = make_store(tmp_path)
    store.add("192.168.1.1", "root", "pw")
    with pytest.raises(DeviceStoreError):
        store.add(" 192.168.1.1 ", "root", "pw2")


def test_update_can_rotate_password(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "old")
    store.update(rec.id, password="new", name="renamed")
    assert store.password_of(store.get(rec.id)) == "new"
    assert store.get(rec.id).name == "renamed"


def test_remove_and_unknown_id(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.2", "root", "pw")
    store.remove(rec.id)
    assert store.get(rec.id) is None
    with pytest.raises(DeviceStoreError):
        store.remove(rec.id)


# --- DeviceStore rules beyond the brief's smoke tests -----------------------


def test_store_error_is_user_error():
    assert issubclass(DeviceStoreError, UserError)


def test_missing_file_is_empty_inventory(tmp_path):
    store = make_store(tmp_path)
    assert store.list() == []
    assert store.get("unknown") is None


def test_add_trims_host_and_generates_short_hex_id(tmp_path):
    rec = make_store(tmp_path).add("  192.168.1.10  ", "root", "pw", name="lab")
    assert rec.host == "192.168.1.10"
    assert len(rec.id) == 12 and all(ch in "0123456789abcdef" for ch in rec.id)
    assert isinstance(rec.created_at, float)


def test_blank_host_rejected(tmp_path):
    with pytest.raises(DeviceStoreError):
        make_store(tmp_path).add("   ", "root", "pw")


def test_duplicate_host_is_case_insensitive(tmp_path):
    store = make_store(tmp_path)
    store.add("Router.Local", "root", "pw")
    with pytest.raises(DeviceStoreError):
        store.add("router.local", "root", "pw2")


def test_file_is_json_with_devices_list_and_dpapi_cipher(tmp_path):
    rec = make_store(tmp_path).add("10.0.0.1", "root", "s3cret", name="lab")
    payload = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
    assert list(payload) == ["devices"]
    assert payload["devices"] == [
        {
            "id": rec.id,
            "host": "10.0.0.1",
            "username": "root",
            "name": "lab",
            "password_cipher": rec.password_cipher,
            "created_at": rec.created_at,
        }
    ]
    assert rec.password_cipher.startswith("dpapi1:")


def test_list_sorts_by_created_at(tmp_path):
    store = make_store(tmp_path)
    first = store.add("10.0.0.1", "root", "pw")
    second = store.add("10.0.0.2", "root", "pw")
    path = tmp_path / "devices.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    for entry in payload["devices"]:
        entry["created_at"] = 200.0 if entry["id"] == first.id else 100.0
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert [rec.id for rec in store.list()] == [second.id, first.id]


def test_update_unknown_id_rejected(tmp_path):
    with pytest.raises(DeviceStoreError):
        make_store(tmp_path).update("does-not-exist", name="x")


def test_update_can_change_host_but_rejects_duplicate(tmp_path):
    store = make_store(tmp_path)
    first = store.add("10.0.0.1", "root", "pw")
    second = store.add("10.0.0.2", "root", "pw")
    updated = store.update(second.id, host="  10.0.0.9  ", username="admin")
    assert updated.id == second.id
    assert updated.host == "10.0.0.9" and updated.username == "admin"
    assert updated.created_at == second.created_at
    with pytest.raises(DeviceStoreError):
        store.update(second.id, host=" 10.0.0.1 ")
    assert store.get(second.id).host == "10.0.0.9"
    assert store.get(first.id).host == "10.0.0.1"
    # Re-submitting the record's own host (even re-cased) is not a duplicate.
    same = store.update(first.id, host="10.0.0.1", name="kept")
    assert same.host == "10.0.0.1" and same.name == "kept"


def test_update_without_changes_returns_equal_record(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "pw", name="lab")
    unchanged = store.update(rec.id)
    assert unchanged == rec
    assert store.list() == [rec]


def test_custom_encrypt_decrypt_are_injected(tmp_path):
    calls: list[tuple[str, str]] = []

    def encrypt(plain: str) -> str:
        calls.append(("encrypt", plain))
        return "test1:" + plain[::-1]

    def decrypt(token: str) -> str:
        calls.append(("decrypt", token))
        assert token.startswith("test1:")
        return token[len("test1:") :][::-1]

    store = DeviceStore(path=tmp_path / "devices.json", encrypt=encrypt, decrypt=decrypt)
    rec = store.add("10.0.0.1", "root", "s3cret")
    assert rec.password_cipher == "test1:terc3s"
    assert "s3cret" not in (tmp_path / "devices.json").read_text(encoding="utf-8")
    assert store.password_of(store.get(rec.id)) == "s3cret"
    store.update(rec.id, password="new")
    assert store.password_of(store.get(rec.id)) == "new"
    assert calls == [
        ("encrypt", "s3cret"),
        ("decrypt", "test1:terc3s"),
        ("encrypt", "new"),
        ("decrypt", "test1:wen"),
    ]


def test_default_path_is_tool_folder_data(tmp_path, monkeypatch):
    """Default inventory lives beside the tool (data/), not in ~/.bpi-fleet."""
    monkeypatch.setattr(devices_mod, "data_dir", lambda: tmp_path)
    rec = DeviceStore().add("10.0.0.1", "root", "pw")
    assert (tmp_path / "devices.json").is_file()
    assert DeviceStore().get(rec.id) == rec


def test_corrupt_file_raises_store_error(tmp_path):
    path = tmp_path / "devices.json"
    for content in (
        b"{not json",
        b"[]",
        b'{"devices": "nope"}',
        b'{"devices": [{"id": "x"}]}',
        b'{"devices": [{"id": 1, "host": "h", "username": "u", "name": "", '
        b'"password_cipher": "c", "created_at": 1.0}]}',
        b"\xff\xfe",
    ):
        path.write_bytes(content)
        with pytest.raises(DeviceStoreError):
            DeviceStore(path=path).list()


def _inventory_with_created_at(created_at: str) -> bytes:
    return (
        b'{"devices": [{"id": "x", "host": "h", "username": "u", "name": "", '
        b'"password_cipher": "c", "created_at": ' + created_at.encode("ascii") + b"}]}"
    )


def test_out_of_range_created_at_is_corrupt_file(tmp_path):
    path = tmp_path / "devices.json"
    for literal in (str(10**400), str(-(10**400))):
        path.write_bytes(_inventory_with_created_at(literal))
        with pytest.raises(DeviceStoreError):
            DeviceStore(path=path).list()


def test_non_finite_created_at_is_corrupt_file(tmp_path):
    path = tmp_path / "devices.json"
    for literal in ("NaN", "Infinity", "-Infinity"):
        path.write_bytes(_inventory_with_created_at(literal))
        with pytest.raises(DeviceStoreError):
            DeviceStore(path=path).list()


def test_excessive_json_nesting_is_corrupt_file(tmp_path):
    path = tmp_path / "devices.json"
    path.write_bytes(b'{"devices": ' + b"[" * 3000 + b"]" * 3000 + b"}")
    with pytest.raises(DeviceStoreError):
        DeviceStore(path=path).list()


def test_corrupt_file_is_not_overwritten_by_add(tmp_path):
    path = tmp_path / "devices.json"
    path.write_bytes(b"{broken")
    with pytest.raises(DeviceStoreError):
        DeviceStore(path=path).add("10.0.0.1", "root", "pw")
    assert path.read_bytes() == b"{broken"


def test_write_creates_parent_and_leaves_only_inventory(tmp_path):
    path = tmp_path / "nested" / "devices.json"
    DeviceStore(path=path).add("10.0.0.1", "root", "pw")
    assert [entry.name for entry in path.parent.iterdir()] == ["devices.json"]


def test_failed_replace_keeps_previous_inventory_and_cleans_temp(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "pw")
    before = (tmp_path / "devices.json").read_bytes()

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(devices_mod.os, "replace", fail_replace)
    with pytest.raises(DeviceStoreError):
        store.add("10.0.0.2", "root", "pw")
    assert (tmp_path / "devices.json").read_bytes() == before
    assert [entry.name for entry in tmp_path.iterdir()] == ["devices.json"]
    assert [entry.id for entry in store.list()] == [rec.id]


def test_unencodable_text_maps_to_store_error_and_keeps_previous_inventory(tmp_path):
    """M2: a lone-surrogate name/host surfaces as DeviceStoreError, not UnicodeEncodeError."""
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "pw")
    before = (tmp_path / "devices.json").read_bytes()

    # json.dump(ensure_ascii=False) raises UnicodeEncodeError on lone surrogates.
    for kwargs in (
        {"host": "10.0.0.2", "username": "root", "password": "pw", "name": "bad\ud800"},
        {"host": "bad\ud800", "username": "root", "password": "pw"},
    ):
        with pytest.raises(DeviceStoreError):
            store.add(**kwargs)
    assert (tmp_path / "devices.json").read_bytes() == before
    assert [entry.id for entry in store.list()] == [rec.id]
    assert [entry.name for entry in tmp_path.iterdir()] == ["devices.json"]


def test_concurrent_adds_do_not_lose_records(tmp_path):
    def slow_encrypt(plain: str) -> str:
        time.sleep(0.02)
        return "test1:" + plain

    store = DeviceStore(
        path=tmp_path / "devices.json",
        encrypt=slow_encrypt,
        decrypt=lambda token: token[len("test1:") :],
    )
    errors: list[BaseException] = []

    def add(index: int) -> None:
        try:
            store.add(f"10.0.0.{index}", "root", "pw")
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(exc)

    threads = [threading.Thread(target=add, args=(index,)) for index in range(1, 5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)
    assert not errors
    assert sorted(entry.host for entry in store.list()) == [f"10.0.0.{i}" for i in range(1, 5)]


def test_two_store_instances_do_not_lose_additions(tmp_path):
    path = tmp_path / "devices.json"
    encrypt_entered = threading.Event()
    release_encrypt = threading.Event()

    def blocking_encrypt(plain: str) -> str:
        encrypt_entered.set()
        assert release_encrypt.wait(timeout=5.0), "test did not release encrypt"
        return "test1:" + plain

    def decrypt(token: str) -> str:
        return token[len("test1:") :]

    first = DeviceStore(path=path, encrypt=blocking_encrypt, decrypt=decrypt)
    second = DeviceStore(path=path, encrypt=lambda plain: "test1:" + plain, decrypt=decrypt)
    errors: list[BaseException] = []

    def add_first() -> None:
        try:
            first.add("10.0.0.1", "root", "pw")
        except BaseException as exc:  # surfaced by the assertion below
            errors.append(exc)

    def add_second() -> None:
        try:
            second.add("10.0.0.2", "root", "pw")
        except BaseException as exc:  # surfaced by the assertion below
            errors.append(exc)

    first_thread = threading.Thread(target=add_first)
    first_thread.start()
    assert encrypt_entered.wait(timeout=5.0)
    second_thread = threading.Thread(target=add_second)
    second_thread.start()
    # If the two instances are not serialized, the second add completes while
    # the first one is paused in encrypt and is then overwritten by the first.
    second_thread.join(timeout=0.3)
    release_encrypt.set()
    first_thread.join(timeout=5.0)
    second_thread.join(timeout=5.0)
    assert not errors
    assert sorted(entry.host for entry in first.list()) == ["10.0.0.1", "10.0.0.2"]
    assert sorted(entry.host for entry in second.list()) == ["10.0.0.1", "10.0.0.2"]


def test_empty_password_roundtrips(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "")
    loaded = store.get(rec.id)
    assert loaded is not None and store.password_of(loaded) == ""


def test_password_of_invalid_cipher_raises_secrets_error(tmp_path):
    store = make_store(tmp_path)
    rec = store.add("10.0.0.1", "root", "pw")
    broken = replace(rec, password_cipher="dpapi1:AAAA")
    with pytest.raises(SecretsError):
        store.password_of(broken)


# --- DPAPI secret helpers ---------------------------------------------------


@pytest.mark.parametrize("plain", ["s3cret", "密码-ñ", ""])
def test_protect_returns_dpapi_prefix_and_roundtrips(plain):
    token = secrets_mod.protect(plain)
    assert token.startswith("dpapi1:")
    raw = base64.b64decode(token[len("dpapi1:") :], validate=True)
    assert raw
    if plain:
        assert plain not in token
        assert plain.encode("utf-8") not in raw
    assert secrets_mod.unprotect(token) == plain


@pytest.mark.parametrize(
    "token",
    [
        "",
        "s3cret",
        "dpapi2:" + base64.b64encode(b"x").decode("ascii"),
        "dpapi1:",
        "dpapi1:not base64!",
        "dpapi1:AAAA",
    ],
)
def test_unprotect_rejects_bad_tokens(token):
    with pytest.raises(SecretsError):
        secrets_mod.unprotect(token)


def test_unprotect_failure_message_includes_windows_error():
    with pytest.raises(SecretsError, match=r"CryptUnprotectData failed: \[WinError \d+\]"):
        secrets_mod.unprotect("dpapi1:AAAA")


def test_unprotect_rejects_tampered_ciphertext():
    token = secrets_mod.protect("s3cret")
    raw = bytearray(base64.b64decode(token[len("dpapi1:") :], validate=True))
    raw[len(raw) // 2] ^= 0x01
    tampered = "dpapi1:" + base64.b64encode(bytes(raw)).decode("ascii")
    with pytest.raises(SecretsError):
        secrets_mod.unprotect(tampered)


def test_device_record_exposes_brief_fields():
    rec = DeviceRecord(
        id="dev0123456789",
        host="192.168.199.1",
        username="root",
        name="lab-1",
        password_cipher="dpapi1:AAAA",
        created_at=1234.5,
    )
    assert (rec.id, rec.host, rec.username, rec.name, rec.created_at) == (
        "dev0123456789",
        "192.168.199.1",
        "root",
        "lab-1",
        1234.5,
    )
    assert rec.password_cipher == "dpapi1:AAAA"
