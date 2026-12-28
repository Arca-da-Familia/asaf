"""Conferência diária (GitHub Actions, ver .github/workflows/tarefa-diaria-lembretes.yml): a cobrança do mês, que a rotina do dia 1 gera, saiu? Do dia 2 em diante, se a
geração do mês não foi feita e há associado a cobrar, sai com 1 (o passo fica vermelho) até a cobrança ser gerada: pela tela, em Financeiro, ou rodando a
"Tarefa Mensal". Só confere, nunca gera nada, e imprime só a contagem (o registro do GitHub é público).

Uso: `python scripts/conferir_cobranca_do_mes.py` a partir da raiz do repositório, com `DATABASE_URL` no ambiente."""
import sys

from app.database import SessaoLocal
from app.models.core import AuditLog
from app.services import comunicacao, contribuicoes


def main() -> int:
    hoje = comunicacao.hoje()
    if hoje.day == 1:
        print("[conferir-cobranca] dia 1: a cobrança do mês ainda pode sair hoje")
        return 0
    db = SessaoLocal()
    try:
        competencia = hoje.strftime("%Y-%m")
        # o sinal é o registro da própria geração em lote: um título do mês pode ser de uma pessoa só (quem pagou adiantado, por exemplo)
        ja_saiu = db.query(AuditLog.id_log).filter(
            AuditLog.acao == "GERACAO_COBRANCAS_LOTE", AuditLog.dados_depois.contains(f'"competencia": "{competencia}"'),
        ).first()
        a_cobrar = 0 if ja_saiu else contribuicoes.gerar_cobrancas(db, competencia=competencia, confirmar=False)["total_gerados"]
        if a_cobrar:
            print(f"[conferir-cobranca] a cobrança de {hoje:%m/%Y} ainda NÃO saiu: {a_cobrar} associado(s) a cobrar")
            return 1
        print(f"[conferir-cobranca] cobrança de {hoje:%m/%Y}: nada pendente")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
