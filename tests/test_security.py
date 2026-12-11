from vpswatch.security import SecretBox, hash_password, verify_password


def test_password_hash():
    stored = hash_password("long enough password")
    assert verify_password("long enough password", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("x", "garbage")


def test_secret_box_persists_key(tmp_path):
    a = SecretBox(tmp_path / "secret.key")
    token = a.encrypt("socks5://u:p@1.2.3.4:1080")
    assert SecretBox(tmp_path / "secret.key").decrypt(token) == "socks5://u:p@1.2.3.4:1080"
