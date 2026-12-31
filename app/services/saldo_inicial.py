"""Saldo inicial da conta financeira: o dinheiro que a conta já tinha no dia em que os lançamentos começam no sistema (o do relatório de dezembro aprovado
pelo Conselho Fiscal). É um lançamento comum do razão, débito na conta e crédito numa conta de Patrimônio Líquido: não é receita nem despesa, e o saldo
continua sendo só a soma dos lançamentos. Uma vez por conta; o erro se corrige pelo estorno, que fica na mesma data (app/services/estorno.py)."""
from datetime import date, datetime, time
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.financeiro import ContaFinanceira, LancamentoContabil, PartidaContabil, PlanoDeContas
from app.services import contabilidade
from app.services.busca import LIMITE_DO_INTEIRO_DO_BANCO

TIPO_ORIGEM = "SALDO_INICIAL"


def numero_do_banco(numero: int) -> int:
    """O número que não cabe na coluna do banco vira o 0, que não é de nenhuma conta: a resposta é "não encontrada", nunca um erro do servidor."""
    return numero if abs(numero) <= LIMITE_DO_INTEIRO_DO_BANCO else 0


def _validos_da_conta(db: Session, id_conta: int):
    """Os lançamentos que valem naquela conta: nem os estornados, nem os estornos deles."""
    return (
        db.query(LancamentoContabil).join(PartidaContabil, PartidaContabil.id_lancamento == LancamentoContabil.id_lancamento)
        .filter(PartidaContabil.id_conta == id_conta, LancamentoContabil.estornado.is_(False), LancamentoContabil.tipo_origem != "ESTORNO")
    )


def por_conta(db: Session) -> dict[int, dict]:
    """{id da conta contábil: o saldo inicial que vale nela}, numa consulta só."""
    linhas = (
        db.query(PartidaContabil.id_conta, PartidaContabil.valor, LancamentoContabil)
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .filter(LancamentoContabil.tipo_origem == TIPO_ORIGEM, LancamentoContabil.estornado.is_(False), PartidaContabil.tipo_partida == contabilidade.DEBITO)
        .all()
    )
    return {
        id_conta: {
            "valor": valor, "data": lancamento.data_competencia.date(), "id_lancamento": lancamento.id_lancamento,
            "numero_sequencial": lancamento.numero_sequencial,
        }
        for id_conta, valor, lancamento in linhas
    }


def lancar(
    db: Session, *, id_conta_financeira: int, valor: Decimal, data: date, id_conta_patrimonio: int, origem: str, id_usuario: Optional[int],
) -> LancamentoContabil:
    """Não confirma a transação: quem chama confirma junto com a Auditoria."""
    # a linha da conta fica travada: dois envios ao mesmo tempo não gravam dois saldos iniciais
    conta = db.query(ContaFinanceira).filter(ContaFinanceira.id_conta_financeira == numero_do_banco(id_conta_financeira)).with_for_update().first()
    if conta is None:
        raise HTTPException(status_code=404, detail="Conta financeira não encontrada.")
    if not conta.ativo:
        raise HTTPException(status_code=400, detail="Esta conta financeira está inativa e não recebe lançamento.")
    patrimonio = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == numero_do_banco(id_conta_patrimonio)).first()
    if patrimonio is None:
        raise HTTPException(status_code=404, detail="Conta de patrimônio não encontrada.")
    contabilidade.exigir_tipo_conta(patrimonio, ["Patrimônio Líquido"], "A contrapartida do saldo inicial")
    if _validos_da_conta(db, conta.id_conta).filter(LancamentoContabil.tipo_origem == TIPO_ORIGEM).first():
        raise HTTPException(status_code=409, detail="Esta conta já tem saldo inicial. Para corrigir, estorne o lançamento dele, com o motivo, e lance de novo.")
    inicio = datetime.combine(data, time.min)
    anterior = _validos_da_conta(db, conta.id_conta).filter(LancamentoContabil.data_competencia < inicio).order_by(LancamentoContabil.data_competencia).first()
    if anterior:
        raise HTTPException(
            status_code=409,
            detail=f"Esta conta já tem lançamento de {anterior.data_competencia:%d/%m/%Y}, antes da data informada: o saldo inicial contaria esse dinheiro duas vezes. "
                   "Use a data do primeiro lançamento ou uma anterior.",
        )
    return contabilidade.criar_lancamento(
        db, historico=f"Saldo inicial: {origem}", tipo_origem=TIPO_ORIGEM, id_usuario=id_usuario, data_competencia=inicio,
        partidas=[(conta.id_conta, contabilidade.DEBITO, valor), (patrimonio.id_conta, contabilidade.CREDITO, valor)],
    )
