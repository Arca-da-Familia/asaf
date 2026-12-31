"""O último passo de cada rotina agendada (.github/workflows/tarefa-*.yml), só quando ela falhou: avisa no sino do Financeiro e por e-mail ao Presidente (ver
app/services/falha_de_rotina.py). Imprime só contagens: o registro do GitHub é público.

Uso: `python scripts/avisar_falha_de_rotina.py <rotina>` a partir da raiz do repositório, com `DATABASE_URL` e o SMTP no ambiente."""
import sys

from app.database import SessaoLocal
from app.services import falha_de_rotina


def main(rotina: str) -> int:
    if rotina not in falha_de_rotina.ROTINAS:
        print(f"[falha-de-rotina] rotina desconhecida: use {', '.join(falha_de_rotina.ROTINAS)}")
        return 1
    with SessaoLocal() as db:
        resultado = falha_de_rotina.avisar(db, rotina)
    print(f"[falha-de-rotina] {rotina}: {resultado}")
    return 0 if resultado["ja_avisado"] or resultado["email"] == "enviado" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
