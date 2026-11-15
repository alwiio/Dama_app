"""Создаёт локальные секреты, никогда не перезаписывает существующий .env."""
from pathlib import Path
import secrets
from cryptography.fernet import Fernet
root = Path(__file__).resolve().parents[1]
p = root / '.env'
if p.exists():
    print('.env уже существует; сохранён без изменений.')
else:
    with p.open('x') as f:
        f.write(f'SECRET_KEY={secrets.token_hex(32)}\nENCRYPTION_KEY={Fernet.generate_key().decode()}\nMONGO_URI=mongodb://127.0.0.1:27017/\nMONGO_DB=dama_ecology\n')
    p.chmod(0o600)
    print('Создан .env с уникальными секретами. Сохраните ключ шифрования отдельно.')
