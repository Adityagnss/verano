"""Master keys can come from a file, only one source is allowed, and rotation keeps old secrets readable."""

from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import SecretBox, SecretDecryptionFailed

pytestmark = pytest.mark.unit


def test_master_keys_are_read_from_a_file_split_by_commas_or_lines(tmp_path: Path) -> None:
    keys_file = tmp_path / "keys"
    keys_file.write_text("k1\nk2,k3\n\n", encoding="utf-8")

    assert Settings(_env_file=None, master_keys_file=keys_file).master_key_list() == ["k1", "k2", "k3"]


def test_setting_both_master_keys_and_a_master_keys_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="not both"):
        Settings(_env_file=None, master_keys=Fernet.generate_key().decode(), master_keys_file=tmp_path / "keys")


def test_after_rotation_old_secrets_still_decrypt_and_new_ones_use_the_new_key(tmp_path: Path) -> None:
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    old_ciphertext = SecretBox(Settings(_env_file=None, master_keys=old)).encrypt("stored before")
    keys_file = tmp_path / "keys"
    keys_file.write_text(f"{new}\n{old}\n", encoding="utf-8")

    rotated = SecretBox(Settings(_env_file=None, master_keys_file=keys_file))

    assert rotated.decrypt(old_ciphertext) == "stored before"
    with pytest.raises(SecretDecryptionFailed):
        SecretBox(Settings(_env_file=None, master_keys=old)).decrypt(rotated.encrypt("stored after"))
