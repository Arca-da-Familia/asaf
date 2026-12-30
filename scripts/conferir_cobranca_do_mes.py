"""Conferência diária (GitHub Actions, ver .github/workflows/tarefa-diaria-lembretes.yml): a cobrança do mês, que a rotina do dia 1 gera, saiu? Do dia 2 em diante, se a
geração do mês não foi feita, ou a última deixou gente de fora, sai com 1 (o passo fica vermelho) todo dia enquanto houver associado a cobrar (falta gerar: pela tela, em Financeiro, ou
rodando a "Tarefa Mensal") ou associado que o cadastro não deixa cobrar (falta acertar o cadastro e gerar). Só confere, nunca gera nada, e imprime só a contagem (o registro do GitHub é público).

Uso: `python scripts/conferir_cobranca_do_mes.py` a partir da raiz do repositório, com `DATABASE_URL` no ambiente."""
import json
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
        ultima = db.query(AuditLog.dados_depois).filter(
            AuditLog.acao == "GERACAO_COBRANCAS_LOTE", AuditLog.dados_depois.contains(f'"competencia": "{competencia}"'),
        ).order_by(AuditLog.id_log.desc()).first()
        if ultima is None or json.loads(ultima[0]).get("total_sem_cobranca"):
            previa = contribuicoes.gerar_cobrancas(db, competencia=competencia, confirmar=False)
            a_cobrar, sem_cobranca = previa["total_gerados"], sum(previa["sem_cobranca"].values())
            if a_cobrar:
                print(f"[conferir-cobranca] a cobrança de {hoje:%m/%Y} ainda NÃO saiu para todos: {a_cobrar} associado(s) a cobrar")
            if sem_cobranca:
                print(f"[conferir-cobranca] {sem_cobranca} associado(s) sem cobrança em {hoje:%m/%Y}: acerte o cadastro (a prévia de Gerar cobranças diz quem são) e gere de novo")
            if a_cobrar or sem_cobranca:
                return 1
        print(f"[conferir-cobranca] cobrança de {hoje:%m/%Y}: nada pendente")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
