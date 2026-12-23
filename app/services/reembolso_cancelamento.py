"""v4.9 (FASE 4) - reembolso por cancelamento (inscrição de evento paga ou reserva de espaço
paga). Nunca estorna o título original (o dinheiro realmente entrou - ver o comentário de
`TituloFinanceiro.id_titulo_reembolso_de`, app/models/financeiro.py): gera um título "A Pagar"
novo, devolvendo o percentual aplicável, pago pelo mesmo `POST /baixar-titulo/` de sempre - nunca
uma devolução "por fora". Só processa reembolso de título que já foi de fato PAGO - título ainda
pendente no cancelamento simplesmente deixa de ser cobrado (fora do escopo desta versão decidir o
que fazer com dívida não paga cancelada - isso já é outro problema, pré-existente)."""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.config_cache import obter_configuracao
from app.models.financeiro import LancamentoContabil, PartidaContabil, TituloFinanceiro
from app.services.contabilidade import CREDITO

_CHAVE_PERCENTUAL_PADRAO = "PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO"


def calcular_percentual_reembolso(
    db: Session, *, horas_ate_evento: float, prazo_horas: int, percentual_override: Optional[Decimal],
) -> Decimal:
    """Dentro do prazo (cancelou com antecedência suficiente) = reembolso total, sempre - nunca
    configurável pra baixo disso, cancelar a tempo nunca deveria custar nada. Fora do prazo usa o
    percentual configurado (por evento/espaço, ou o padrão global) - pode ser 0 (sem reembolso
    nenhum fora do prazo) até 100 (reembolso total mesmo em cima da hora, se a diretoria decidir
    assim)."""
    if horas_ate_evento >= prazo_horas:
        return Decimal("100")
    if percentual_override is not None:
        return Decimal(percentual_override)
    return Decimal(obter_configuracao(db, _CHAVE_PERCENTUAL_PADRAO, "0") or "0")


def travar_titulo(db: Session, id_titulo: Optional[int]) -> Optional[TituloFinanceiro]:
    """O título relido e seguro até o fim da operação: o que se decide sobre ele (cobrar, encerrar, devolver) vale com o que está gravado agora."""
    if id_titulo is None:
        return None
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).populate_existing().with_for_update().first()


def valor_pago(db: Session, titulo: TituloFinanceiro) -> Decimal:
    """Quanto já entrou de um título a receber. O cancelado tem saldo zero sem ter sido pago: nele, quem responde é o razão (o que foi creditado, menos o que foi estornado)."""
    if titulo.status != "Cancelado":
        return titulo.valor_original - titulo.saldo_devedor
    partidas = (
        db.query(PartidaContabil.tipo_partida, PartidaContabil.valor)
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .filter(LancamentoContabil.id_titulo == titulo.id_titulo, PartidaContabil.id_conta == titulo.id_conta_contabil)
        .all()
    )
    return sum((valor if tipo == CREDITO else -valor for tipo, valor in partidas), Decimal("0"))


def devolucao_de(db: Session, titulo: TituloFinanceiro) -> Optional[TituloFinanceiro]:
    """A devolução já registrada deste título, se houver (a cancelada não conta)."""
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo_reembolso_de == titulo.id_titulo, TituloFinanceiro.status != "Cancelado").first()


def gerar_reembolso(
    db: Session, *, titulo_original: TituloFinanceiro, percentual: Decimal, motivo: str, id_usuario: Optional[int] = None,
) -> Optional[TituloFinanceiro]:
    """Um pagamento gera no máximo uma devolução: com o título seguro, a segunda tentativa (clique duplo, inscrição reativada e cancelada outra vez) não registra nada."""
    titulo_original = travar_titulo(db, titulo_original.id_titulo)
    if percentual <= 0 or titulo_original.status != "Pago" or devolucao_de(db, titulo_original) is not None:
        return None
    valor_reembolso = (titulo_original.valor_original * percentual / Decimal("100")).quantize(Decimal("0.01"))
    if valor_reembolso <= 0:
        return None

    reembolso = TituloFinanceiro(
        tipo_titulo="A Pagar", id_conta_contabil=titulo_original.id_conta_contabil,
        id_associado=titulo_original.id_associado,
        descricao=f"Reembolso ({percentual}%) - {motivo} - título original #{titulo_original.id_titulo}",
        valor_original=valor_reembolso, saldo_devedor=valor_reembolso,
        data_vencimento=datetime.utcnow(), status="Pendente",
        id_titulo_reembolso_de=titulo_original.id_titulo,
    )
    db.add(reembolso)
    db.flush()  # quem cancela grava a devolução junto com o cancelamento
    return reembolso
