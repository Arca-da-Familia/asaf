"""O estorno de um lançamento desfaz também o que NASCEU dele, conforme a origem (`tipo_origem`), numa transação só (quem chama confirma):

- BAIXA_TITULO: devolve ao título só o que a baixa quitou (não o que virou crédito) e zera o crédito do pagamento a maior;
- BAIXA_TITULO e APLICACAO_CREDITO de inscrição, evento ou reserva já cancelados: a dívida não volta e a devolução acompanha (reembolso_cancelamento.py);
- o mesmo, com a devolução já paga: só o Presidente, e o que saiu vira perda (o lançamento PERDA_DE_DEVOLUCAO, que não se estorna);
- BAIXA_TITULO e APLICACAO_CREDITO de dívida já renegociada: o valor volta como mais uma parcela do acordo;
- APLICACAO_CREDITO: devolve a dívida ao título e o crédito à pessoa;
- RECONHECIMENTO_RECEITA_DIFERIDA: é um acerto entre contas, não mexe na dívida; o mês volta a poder ser reconhecido;
- DOACAO: o título é cancelado (não vira dívida de quem doou), o recibo deixa de valer e o pedido do site volta para "não localizado";
- TRANSFERENCIA e as demais: só o razão.

Quando desfazer cobraria a pessoa duas vezes ou deixaria dinheiro que não existe, recusa (409) dizendo o que fazer antes. As linhas são travadas sempre na
mesma ordem (título, lançamento, crédito, devolução, exercício), para dois estornos ao mesmo tempo não se atropelarem."""
import re
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.doacoes import Doacao
from app.models.financeiro import CreditoAssociado, LancamentoContabil, NegociacaoDivida, ReconhecimentoReceitaDiferida, TituloFinanceiro
from app.models.intencoes_de_doacao import NAO_LOCALIZADA, IntencaoDeDoacao
from app.services import auditoria_financeira, contabilidade, contribuicoes, divida_de_quem_saiu, reembolso_cancelamento
from app.services.formato import reais

_MAIOR_NUMERO = 2**31 - 1  # o maior número de lançamento que o banco guarda
_QUITAM_O_TITULO = ("BAIXA_TITULO", "APLICACAO_CREDITO")
_CREDITO_NO_HISTORICO = re.compile(r"^Aplicação de crédito #(\d+) ")


def excedente_da_baixa(lancamento: LancamentoContabil) -> Decimal:
    """O que foi pago a mais: a baixa tem duas partidas (a conta do título e o caixa) e, só no pagamento a maior, uma terceira com o que virou crédito."""
    return sum((p.valor for p in lancamento.partidas[2:]), Decimal("0"))


def _travar(consulta):
    return consulta.with_for_update().populate_existing()


def _credito_da_baixa(db: Session, baixa: LancamentoContabil) -> CreditoAssociado:
    """Cada baixa a maior cria um crédito, na mesma transação: o enésimo crédito do título é o da enésima baixa a maior dele."""
    baixas = (
        db.query(LancamentoContabil)
        .filter(LancamentoContabil.id_titulo == baixa.id_titulo, LancamentoContabil.tipo_origem == "BAIXA_TITULO")
        .order_by(LancamentoContabil.id_lancamento).all()
    )
    a_maior = [l.id_lancamento for l in baixas if excedente_da_baixa(l) > 0]
    creditos = _travar(db.query(CreditoAssociado).filter(CreditoAssociado.id_titulo_origem == baixa.id_titulo).order_by(CreditoAssociado.id_credito)).all()
    credito = creditos[a_maior.index(baixa.id_lancamento)] if len(creditos) == len(a_maior) else None
    if credito is None or credito.valor_original != excedente_da_baixa(baixa):
        raise HTTPException(status_code=409, detail="Não foi possível achar o crédito que esta baixa gerou. Nada foi estornado: avise o suporte do sistema.")
    return credito


def _credito_aplicado(db: Session, lancamento: LancamentoContabil) -> CreditoAssociado:
    achado = _CREDITO_NO_HISTORICO.match(lancamento.historico or "")
    credito = _travar(db.query(CreditoAssociado).filter(CreditoAssociado.id_credito == int(achado.group(1)))).first() if achado else None
    if credito is None:
        raise HTTPException(status_code=409, detail="Não foi possível achar o crédito usado neste lançamento. Nada foi estornado: avise o suporte do sistema.")
    return credito


def _desfazer_reconhecimentos(db: Session, titulo: TituloFinanceiro, motivo: str, id_usuario: Optional[int]) -> list[str]:
    """O pagamento de um título de vários meses foi desfeito: a receita dos meses já reconhecidos também sai."""
    feitos = db.query(ReconhecimentoReceitaDiferida).filter(ReconhecimentoReceitaDiferida.id_titulo == titulo.id_titulo).order_by(ReconhecimentoReceitaDiferida.competencia).all()
    for feito in feitos:
        lancamento = db.query(LancamentoContabil).filter(LancamentoContabil.id_lancamento == feito.id_lancamento).one()
        if not lancamento.estornado:
            contabilidade.estornar_lancamento(db, original=lancamento, motivo=f"o pagamento do título foi estornado ({motivo})", id_usuario=id_usuario)
        db.delete(feito)
    return [feito.competencia for feito in feitos]


def _voltar_ao_acordo(db: Session, titulo: TituloFinanceiro, valor: Decimal) -> dict:
    """O pagamento parcial de uma dívida já renegociada não valia: o que ele tinha quitado volta a ser devido como mais uma parcela do acordo, a pagar em 10 dias
    (decisão do Presidente, 30/12/2026). O título original continua Renegociado, e a dívida é cobrada uma vez só."""
    acordo = _travar(db.query(NegociacaoDivida).filter(NegociacaoDivida.id_negociacao == titulo.id_negociacao_origem)).one()
    outra = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_negociacao_parcela == acordo.id_negociacao).order_by(TituloFinanceiro.id_titulo).first()
    hoje = contabilidade.data_de_competencia(db)
    parcela = TituloFinanceiro(
        tipo_titulo="A Receber", id_conta_contabil=titulo.id_conta_contabil, id_associado=titulo.id_associado,
        descricao=f"Parcela a mais da negociação de dívida #{acordo.id_negociacao} (pagamento do título nº {titulo.id_titulo} estornado)",
        valor_original=valor, saldo_devedor=valor, status="Pendente", id_negociacao_parcela=acordo.id_negociacao,
        data_vencimento=datetime(hoje.year, hoje.month, hoje.day) + timedelta(days=contribuicoes.DIAS_PARA_PAGAR_A_GERADA_COM_ATRASO),
        competencia=outra.competencia, competencia_fim=outra.competencia_fim,
    )
    if divida_de_quem_saiu.nao_se_cobra(db, parcela):
        parcela.status = "Cancelado"
    db.add(parcela)
    acordo.valor_total += valor
    acordo.quantidade_parcelas += 1
    db.flush()
    return {"id_titulo": parcela.id_titulo, "id_negociacao": acordo.id_negociacao, "valor": str(valor)}


def _desfazer_doacao(db: Session, titulo: Optional[TituloFinanceiro], motivo: str, id_usuario: Optional[int]) -> dict:
    if titulo is None:
        return {}
    titulo.status, titulo.saldo_devedor = "Cancelado", Decimal("0")
    doacao = db.query(Doacao).filter(Doacao.id_titulo == titulo.id_titulo).first()
    if doacao is None:
        return {}
    pedidos = _travar(db.query(IntencaoDeDoacao).filter(IntencaoDeDoacao.id_doacao == doacao.id_doacao)).all()
    for pedido in pedidos:
        pedido.status, pedido.id_doacao, pedido.recibo_enviado_por_email = NAO_LOCALIZADA, None, None
        pedido.observacao = f"A doação confirmada (recibo nº {doacao.numero_recibo}) foi estornada: {motivo}"[:300]
        pedido.resolvido_em, pedido.id_usuario_resolucao = datetime.utcnow(), id_usuario
    return {"id_doacao": doacao.id_doacao, "recibo_anulado": doacao.numero_recibo, "pedidos_do_site": [p.protocolo for p in pedidos]}


def _recusar_se_ja_e_perda(db: Session, id_titulo: Optional[int]) -> None:
    if id_titulo and db.query(LancamentoContabil.id_lancamento).filter(
        LancamentoContabil.id_titulo == id_titulo, LancamentoContabil.tipo_origem == reembolso_cancelamento.PERDA_DE_DEVOLUCAO,
    ).first():
        raise HTTPException(status_code=409, detail="Esta devolução foi registrada como perda. Se o dinheiro voltou, registre a entrada dele como uma receita nova.")


def estornar(
    db: Session, *, id_lancamento: int, motivo: str, id_usuario: Optional[int], ip_origem: Optional[str] = None, id_conta_perda: Optional[int] = None,
) -> tuple[LancamentoContabil, LancamentoContabil, dict]:
    """Devolve (original, estorno, o que mais foi desfeito, para a Auditoria). Não confirma a transação. `id_conta_perda`: só com o Presidente, ver `acompanhar_estorno`."""
    if abs(id_lancamento) > _MAIOR_NUMERO:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    id_titulo = db.query(LancamentoContabil.id_titulo).filter(LancamentoContabil.id_lancamento == id_lancamento).scalar()
    titulo = _travar(db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo)).first() if id_titulo else None
    original = _travar(db.query(LancamentoContabil).filter(LancamentoContabil.id_lancamento == id_lancamento)).first()
    if not original:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    if original.tipo_origem == "ESTORNO":
        raise HTTPException(status_code=409, detail="Este lançamento já é um estorno e não se estorna. Se o estorno foi engano, registre o lançamento de novo.")
    if original.estornado:
        raise HTTPException(status_code=400, detail="Este lançamento já foi estornado.")
    # v5.4h: título aprovado pelo Conselho Fiscal está travado (só se estorna depois que um conselheiro reabrir a auditoria dele)
    auditoria_financeira.exigir_titulo_destravado(db, id_titulo, "estornar o lançamento dele")
    _recusar_se_ja_e_perda(db, id_titulo)

    desfeito: dict = {}
    if original.tipo_origem in _QUITAM_O_TITULO and titulo is not None:

        devolvido = contabilidade.valor_total_lancamento(original)
        if original.tipo_origem == "APLICACAO_CREDITO":
            credito = _credito_aplicado(db, original)
            credito.valor += devolvido
            desfeito["credito_devolvido"] = {"id_credito": credito.id_credito, "valor": str(devolvido)}
        elif (excedente := excedente_da_baixa(original)) > 0:
            devolvido -= excedente
            credito = _credito_da_baixa(db, original)
            if credito.valor != credito.valor_original:
                raise HTTPException(
                    status_code=409,
                    detail=f"O pagamento a maior desta baixa virou um crédito, e {reais(credito.valor_original - credito.valor)} dele já foram usados em outro título. "
                           "Estorne primeiro o lançamento que usou o crédito e depois esta baixa.",
                )
            credito.valor = Decimal("0")
            desfeito["credito_anulado"] = {"id_credito": credito.id_credito, "valor": str(excedente)}
        if titulo.competencia_fim:
            meses = _desfazer_reconhecimentos(db, titulo, motivo, id_usuario)
            if meses:
                desfeito["receita_desreconhecida"] = meses
        do_cancelamento = reembolso_cancelamento.acompanhar_estorno(
            db, cobranca=titulo, lancamento=original, valor=devolvido, motivo=motivo, id_usuario=id_usuario, ip_origem=ip_origem, id_conta_perda=id_conta_perda,
        )
        desfeito.update(do_cancelamento)
        if not do_cancelamento:
            titulo.saldo_devedor = min(titulo.saldo_devedor + devolvido, titulo.valor_original)
            if titulo.status == "Renegociado":
                desfeito["parcela_acrescentada"] = _voltar_ao_acordo(db, titulo, devolvido)
            elif titulo.status != "Cancelado":  # desfazer o pagamento não ressuscita uma cobrança cancelada, nem cobra quem saiu do que ele não devia
                titulo.status = "Cancelado" if divida_de_quem_saiu.nao_se_cobra(db, titulo) else "Pendente"
    elif original.tipo_origem == "RECONHECIMENTO_RECEITA_DIFERIDA":
        db.query(ReconhecimentoReceitaDiferida).filter(ReconhecimentoReceitaDiferida.id_lancamento == id_lancamento).delete()
    elif original.tipo_origem == "DOACAO":
        desfeito.update(_desfazer_doacao(db, titulo, motivo, id_usuario))
    if id_conta_perda is not None and "perda" not in desfeito:
        raise HTTPException(status_code=409, detail="Não há perda a registrar: nada saiu além do que ainda se deve devolver. Estorne sem a conta da perda.")

    return original, contabilidade.estornar_lancamento(db, original=original, motivo=motivo, id_usuario=id_usuario), desfeito
