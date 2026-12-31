"""Rotina periódica (GitHub Actions agendado, ver .github/workflows/tarefa-eventos-vagas.yml): avisa no sino da Diretoria os mandatos que acabam em 90, 30, 7
e 1 dia sem ninguém registrado para depois (uma vez em cada marco). Roda como SISTEMA, direto contra o banco.

Uso: `python scripts/avisar_mandatos_vencendo.py` a partir da raiz do repositório, com `DATABASE_URL` no ambiente."""
import sys

from app.database import SessaoLocal
from app.services import avisos_de_mandato


def main() -> int:
    with SessaoLocal() as db:
        print(f"[avisar-mandatos-vencendo] avisos criados: {avisos_de_mandato.avisar(db)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
