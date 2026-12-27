-- FastAPI verifies the sign-in tokens with the public keys. Never "privateKey".
grant select ("id", "publicKey", "expiresAt") on "jwks" to credit_api;
