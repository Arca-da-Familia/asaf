"""v3.2.1/v3.3 (adaptado, 2026-09-17) - rotina mensal automática (disparada pelo GitHub Actions
agendado, ver .github/workflows/tarefa-mensal-financeiro.yml): gera a cobrança do mês corrente,
gera as contas a pagar recorrentes do mês (v3.3). Os lembretes por e-mail (Pix pronto) saíam daqui
também, só no dia 1; desde a v6.2d saem todo dia (scripts/enviar_lembretes_de_mensalidade.py).

Substitui Pix Automático (Resolução BCB 402/506) - exige convênio com um banco/PSP parceiro
pago, sem orçamento hoje (achado confirmado com o usuário). Roda como SISTEMA
(`id_usuario=None`, aparece no AuditLog como ação sem ator humano) - mesmo nível de confiança que
já existe pra rodar migração Alembic direto em produção (`DATABASE_URL` do Key Vault), nenhum
login humano é necessário.

Uso: `python scripts/tarefa_mensal_financeiro.py` a partir da raiz do repositório, com
`DATABASE_URL` já no ambiente."""
import logging
import sys
from datetime import datetime

from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import SessaoLocal
from app.services import contas_a_pagar, contribuicoes

LOG = logging.getLogger("tarefa-mensal")


def _cobrancas_do_mes(db: Session, competencia: str) -> bool:
    """Devolve se ficou tudo certo: ninguém sem a cobrança que devia ter, nem receita por reconhecer. O registro é público: só contagens e motivos."""
    resultado = contribuicoes.gerar_cobrancas(db, competencia=competencia, confirmar=True, id_usuario=None)
    print(f"[tarefa-mensal] cobrancas geradas: {resultado['total_gerados']} (competencia {competencia})")
    # v9.6a - o que não pôde ser cobrado (categoria sem plano da forma de pagamento escolhida, plano sem a conta de receita a reconhecer...)
    for aviso in resultado.get("avisos", []):
        print(f"[tarefa-mensal] AVISO: {aviso}")
    print(
        f"[tarefa-mensal] sem cobrança, como previsto: {resultado['total_ja_existentes'] + resultado['total_cobertos_por_bloco']} já cobrado(s), "
        f"{resultado['total_isentos_totais']} isento(s), {resultado['total_dependentes_pulados']} dependente(s) de família que paga por um só"
    )
    for motivo, quantidade in resultado["sem_cobranca"].items():
        print(f"[tarefa-mensal] FALTOU COBRAR {quantidade} associado(s): {motivo}")
    return not resultado["sem_cobranca"] and not resultado["receita_por_reconhecer"]


def _contas_a_pagar_do_mes(db: Session, competencia: str) -> bool:
    resultado = contas_a_pagar.gerar_contas_a_pagar(db, competencia=competencia, confirmar=True, id_usuario=None)
    # a mesma linha que a rota de Compras grava quando uma pessoa gera (a das cobranças sai de dentro de `gerar_cobrancas`)
    registrar_auditoria(
        db, None, "titulos_financeiros", "GERACAO_CONTAS_A_PAGAR_RECORRENTES",
        dados_depois={"competencia": competencia, "total_gerados": resultado["total_gerados"], "valor_total": str(resultado["valor_total"])},
    )
    print(f"[tarefa-mensal] contas a pagar recorrentes geradas: {resultado['total_gerados']} (competencia {competencia})")
    return True


def main() -> int:
    """Cada parte roda na própria sessão: a falha de uma não impede a outra. O código de saída 1 (alguma parte falhou, alguém ficou sem a cobrança que
    devia ter ou há receita por reconhecer) faz a execução aparecer como falha no GitHub. Resolvido o cadastro, rodar de novo no mesmo mês é seguro: as
    duas gerações pulam o que já existe."""
    competencia = datetime.utcnow().strftime("%Y-%m")
    falhou = False
    for nome, parte in (("cobrancas", _cobrancas_do_mes), ("contas a pagar recorrentes", _contas_a_pagar_do_mes)):
        with SessaoLocal() as db:
            try:
                falhou = not parte(db, competencia) or falhou
            except Exception:
                falhou = True
                LOG.exception("%s: falhou (competencia %s)", nome, competencia)  # em produção, sem a mensagem do erro (app/registro_seguro.py)
    return 1 if falhou else 0


if __name__ == "__main__":
    sys.exit(main())
