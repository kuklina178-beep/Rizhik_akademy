# -*- coding: utf-8 -*-
"""Один раз создаёт пару ключей. Закрытый — в access_private.pem (хранить
только на сервере бота, не публиковать), открытый JWK печатает для index.html."""
import base64
import os
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "access_private.pem")
if os.path.exists(path):
    sys.exit("access_private.pem уже есть — не перезаписываю")
key = ec.generate_private_key(ec.SECP256R1())
with open(path, "wb") as f:
    f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
os.chmod(path, 0o600)
n = key.public_key().public_numbers()
b = lambda v: base64.urlsafe_b64encode(v.to_bytes(32, "big")).rstrip(b"=").decode()
print(f"var ACCESS_PUBLIC_JWK = {{kty:'EC', crv:'P-256',\n    x:'{b(n.x)}',\n    y:'{b(n.y)}'}};")
