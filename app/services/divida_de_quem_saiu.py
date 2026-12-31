"""O que quem saiu ainda deve (decisão do Presidente, 30/12/2026): só o que já devia no dia da saída, inclusive as parcelas de um acordo feito antes dela. Do falecido, nada mais é
cobrado: as cobranças em aberto ficam encerradas por falecimento, cada uma com a sua linha na Auditoria, sem apagar nada (o valor, o que faltava e o razão continuam lá), e voltam
se o falecimento foi lançado por engano (a readmissão)."""
from typing import Optional

from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.financeiro import TituloFinanceiro
from app.models.situacao import DESLIGAMENTO, MudancaSituacao

FALECIMENTO = "FALECIMENTO"  # código do catálogo `motivo_desligamento`
ENCERRADO = "ENCERRADO_POR_FALECIMENTO"
RECUSA = "Este associado faleceu: não se lança cobrança em nome dele."


def faleceu(db: Session, id_associado: int) -> bool:
    if db.query(Associado.status_arrolamento).filter(Associado.id_associado == id_associado).scalar() != "Desligado":
        return False
    ultimo = db.query(MudancaSituacao.motivo).filter(
        MudancaSituacao.id_associado == id_associado, MudancaSituacao.tipo == DESLIGAMENTO,
    ).order_by(MudancaSituacao.id_mudanca.desc()).first()
    return ultimo is not None and ultimo[0] == FALECIMENTO


def _em_aberto(db: Session, id_associado: int):
    return db.query(TituloFinanceiro).filter(
        TituloFinanceiro.id_associado == id_associado, TituloFinanceiro.tipo_titulo == "A Receber", TituloFinanceiro.status == "Pendente",
    )


def nao_se_cobra(db: Session, titulo: TituloFinanceiro) -> bool:
    """O título, se voltasse a ficar em aberto agora, cobraria um falecido, ou quem já saiu por algo que só venceria depois da saída."""
    if titulo.id_associado is None or titulo.tipo_titulo != "A Receber":
        return False
    saida = db.query(Associado.data_desligamento).filter(Associado.id_associado == titulo.id_associado, Associado.status_arrolamento == "Desligado").scalar()
    if saida is None:
        return False
    return faleceu(db, titulo.id_associado) or (titulo.data_vencimento > saida and titulo.id_negociacao_parcela is None)


def encerrar(db: Session, associado: Associado, *, usuario: Optional[Usuario], ip_origem: Optional[str]) -> int:
    """No desligamento já registrado (mas ainda não gravado): devolve quantas cobranças deixaram de valer. Não confirma a transação."""
    db.flush()
    if not faleceu(db, associado.id_associado):
        return _em_aberto(db, associado.id_associado).filter(
            TituloFinanceiro.data_vencimento > associado.data_desligamento, TituloFinanceiro.id_negociacao_parcela.is_(None),
        ).update({"status": "Cancelado"}, synchronize_session=False)
    titulos = _em_aberto(db, associado.id_associado).order_by(TituloFinanceiro.id_titulo).with_for_update().all()
    for titulo in titulos:
        titulo.status = "Cancelado"
        registrar_auditoria(
            db, usuario, "titulos_financeiros", ENCERRADO, id_registro_afetado=titulo.id_titulo,
            dados_antes={"status": "Pendente"}, dados_depois={"status": "Cancelado", "saldo_devedor": str(titulo.saldo_devedor)}, ip_origem=ip_origem, confirmar=False,
        )
    return len(titulos)


def reabrir_do_falecimento(db: Session, associado: Associado, *, usuario: Optional[Usuario], ip_origem: Optional[str]) -> None:
    """O falecimento foi lançado por engano: as cobranças que ele encerrou voltam a valer. Chamar antes de tirar o desligamento. Não confirma a transação."""
    if not faleceu(db, associado.id_associado):
        return
    encerrados = db.query(AuditLog.id_registro_afetado).filter(AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.acao == ENCERRADO)
    titulos = db.query(TituloFinanceiro).filter(
        TituloFinanceiro.id_associado == associado.id_associado, TituloFinanceiro.status == "Cancelado", TituloFinanceiro.saldo_devedor > 0,
        TituloFinanceiro.id_titulo.in_(encerrados),
    ).order_by(TituloFinanceiro.id_titulo).with_for_update().all()
    for titulo in titulos:
        titulo.status = "Pendente"
        registrar_auditoria(
            db, usuario, "titulos_financeiros", "REABERTO_FALECIMENTO_POR_ENGANO", id_registro_afetado=titulo.id_titulo,
            dados_antes={"status": "Cancelado"}, dados_depois={"status": "Pendente", "saldo_devedor": str(titulo.saldo_devedor)}, ip_origem=ip_origem, confirmar=False,
        )
