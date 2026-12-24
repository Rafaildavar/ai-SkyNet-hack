"""Ключи доступа: python -m signal_service.keys crm ingest,read — печатает ключ один раз. Повтор с тем же именем заменяет ключ."""
import sys

from . import api, db

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    db.init()
    print(api.add_key(sys.argv[1], sys.argv[2].split(",")))
