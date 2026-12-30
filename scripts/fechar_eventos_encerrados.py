"""v4.9 (FASE 4) - rotina periódica (disparada pelo GitHub Actions agendado, ver
.github/workflows/tarefa-fechamento-eventos.yml): todo evento encerrado sem `FechamentoEvento`
ainda ganha um automaticamente (inscritos, presentes, arrecadado, custos, resultado), refeito
quando entra ou sai dinheiro depois. Roda como SISTEMA (mesmo raciocínio de scripts/expirar_promocoes_vagas.py), direto contra
o banco de produção. O registro da execução só traz contagens: qual evento foi fechado e o valor
ficam no painel e na Auditoria.

Uso: `python scripts/fechar_eventos_encerrados.py` a partir da raiz do repositório, com
`DATABASE_URL` já no ambiente."""
import sys

from app.database import SessaoLocal
from app.services import fechamento_evento


def main() -> int:
    db = SessaoLocal()
    try:
        resultado = fechamento_evento.fechar_eventos_encerrados_sem_fechamento(db)
        print(f"[fechar-eventos-encerrados] fechamentos gerados: {len(resultado)}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
