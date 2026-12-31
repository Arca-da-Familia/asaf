"""v3.7 (FASE 3) - fechamento mensal com conciliação obrigatória: `fechar_mes` recusa (400) fechar
o mês se o saldo do sistema não bater com o saldo do extrato bancário informado por quem conferiu
- divergência aberta bloqueia o fechamento, sempre. Não existe "forçar fechamento mesmo com
divergência" - a saída correta é investigar a diferença (lançamento faltando, erro de digitação
no extrato) antes de tentar de novo, nunca assinar embaixo de um número que não bate.

Fechado o mês, a conta não recebe mais lançamento até ele (`contabilidade.exigir_mes_em_aberto`): o saldo assinado continua valendo."""
import calendar
from datetime import datetime
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config_cache import obter_configuracao
from app.models.financeiro import ContaFinanceira, Exercicio, LancamentoContabil, PartidaContabil
from app.models.fechamento import FechamentoMensal
from app.services.contabilidade import DEBITO, data_de_competencia
from app.services.formato import reais

TOLERANCIA_CENTAVOS = Decimal("0.01")
CHAVE_DO_DIA = "DIA_PARA_FECHAR_O_MES"
DIA_PADRAO = 15  # enquanto o Presidente não escolhe o critério: o fechamento não tem volta, e as notas do mês ainda chegam no seguinte


def _saldo_sistema_ate_competencia(db: Session, *, id_conta: int, competencia: str) -> Decimal:
    """Saldo da conta contábil (débito soma, crédito subtrai) considerando só lançamentos com
    data de referência até o ÚLTIMO dia da competência - mesma regra de data (`data_competencia`
    ou `data_lancamento`) usada em todo o resto do financeiro desde a v3.1.

    Achado real (2026-09-30, fechamento do mês corrente falhando com "saldo do sistema R$ 0,00"
    mesmo com lançamento do dia): `fim_do_mes` precisa ser o FIM do último dia (23:59:59), nunca
    meia-noite do início dele - `data_vencimento_da_competencia(competencia, 31)` (pensada pra
    data de vencimento, nunca pra corte de saldo) devolve meia-noite, então todo lançamento feito
    depois da meia-noite do próprio último dia do mês (ou seja, qualquer lançamento feito no
    último dia, na prática) ficava fora do saldo. Mesmo padrão de fim de intervalo já usado em
    `app/services/antifraude.py::_intervalo_da_competencia` e
    `app/services/relatorios.py` (ambos `23, 59, 59`), só que esta função nunca tinha sido
    alinhada com eles."""
    ano, mes = (int(p) for p in competencia.split("-"))
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    fim_do_mes = datetime(ano, mes, ultimo_dia, 23, 59, 59)
    data_referencia = func.coalesce(LancamentoContabil.data_competencia, LancamentoContabil.data_lancamento)
    saldo = Decimal("0")
    consulta = (
        db.query(PartidaContabil.tipo_partida, PartidaContabil.valor)
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .filter(PartidaContabil.id_conta == id_conta, data_referencia <= fim_do_mes)
    )
    for tipo_partida, valor in consulta:
        saldo += valor if tipo_partida == DEBITO else -valor
    return saldo


def ler_dia(texto: Optional[str]) -> Optional[int]:
    """O dia escrito na configuração, de 1 a 28 (todo mês tem), ou `None` se não serve."""
    texto = (texto or "").strip()
    return int(texto) if texto.isascii() and texto.isdigit() and 1 <= int(texto) <= 28 else None


def dia_para_fechar(db: Session) -> int:
    """A partir de que dia do mês seguinte o mês pode ser fechado. Fechar não tem volta: o que não for um dia válido vale o padrão."""
    return ler_dia(obter_configuracao(db, CHAVE_DO_DIA, str(DIA_PADRAO))) or DIA_PADRAO


def fechar_mes(
    db: Session, *, competencia: str, id_conta_financeira: int, saldo_extrato_bancario: Decimal, id_usuario: Optional[int],
) -> FechamentoMensal:
    conta_financeira = db.query(ContaFinanceira).filter(ContaFinanceira.id_conta_financeira == id_conta_financeira).first()
    if not conta_financeira:
        raise HTTPException(status_code=404, detail="Conta financeira não encontrada.")

    hoje = data_de_competencia(db)
    if competencia >= f"{hoje.year:04d}-{hoje.month:02d}":
        raise HTTPException(status_code=400, detail=f"A competência {competencia} ainda não acabou: o mês só se fecha depois do último dia dele, com o extrato completo.")
    ano, mes = divmod(int(competencia[:4]) * 12 + int(competencia[5:]), 12)  # o mês seguinte
    pode_fechar_em = datetime(ano, mes + 1, dia_para_fechar(db))
    if hoje < pode_fechar_em:
        raise HTTPException(
            status_code=400,
            detail=f"A competência {competencia} só se fecha a partir de {pode_fechar_em:%d/%m/%Y}: até lá ainda podem chegar notas do mês, e o mês fechado não abre de novo.",
        )
    # quem está lançando segura o exercício (contabilidade.criar_lancamento): esperar aqui garante que o saldo conferido abaixo já tem tudo
    db.query(Exercicio.id_exercicio).filter(Exercicio.status == "Aberto").order_by(Exercicio.id_exercicio).with_for_update(key_share=True).all()

    if db.query(FechamentoMensal).filter(
        FechamentoMensal.competencia == competencia, FechamentoMensal.id_conta_financeira == id_conta_financeira,
    ).first():
        raise HTTPException(status_code=400, detail=f"A competência {competencia} desta conta financeira já está fechada.")

    saldo_sistema = _saldo_sistema_ate_competencia(db, id_conta=conta_financeira.id_conta, competencia=competencia)
    divergencia = saldo_sistema - saldo_extrato_bancario
    if abs(divergencia) > TOLERANCIA_CENTAVOS:
        raise HTTPException(
            status_code=400,
            detail=f"Divergência de {reais(divergencia)} entre o saldo do sistema ({reais(saldo_sistema)}) e o saldo do extrato bancário ({reais(saldo_extrato_bancario)}) - concilie antes de fechar o mês.",
        )

    fechamento = FechamentoMensal(
        competencia=competencia, id_conta_financeira=id_conta_financeira, saldo_sistema=saldo_sistema,
        saldo_extrato_bancario=saldo_extrato_bancario, divergencia=divergencia, id_usuario_conferencia=id_usuario,
    )
    db.add(fechamento)
    db.commit()
    db.refresh(fechamento)
    return fechamento


def listar_fechamentos(db: Session, *, competencia: Optional[str] = None) -> list[FechamentoMensal]:
    consulta = db.query(FechamentoMensal)
    if competencia:
        consulta = consulta.filter(FechamentoMensal.competencia == competencia)
    return consulta.order_by(FechamentoMensal.competencia.desc()).all()
