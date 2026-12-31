"""v4.9 (FASE 4) - reembolso por cancelamento (inscrição de evento paga ou reserva de espaço
paga). Nunca estorna o título original (o dinheiro realmente entrou - ver o comentário de
`TituloFinanceiro.id_titulo_reembolso_de`, app/models/financeiro.py): gera um título "A Pagar"
novo, devolvendo o percentual aplicável, pago pelo mesmo `POST /baixar-titulo/` de sempre - nunca
uma devolução "por fora". Devolve só o que de fato entrou (o título pago em parte devolve a parte);
o que faltava pagar é encerrado por quem cancela (app/services/cobranca_evento.py). Se depois o
pagamento é estornado (não era dali, não caiu no banco), a devolução acompanha: `acompanhar_estorno`. Se ela já tinha sido paga, o que saiu é perda, e só o Presidente registra."""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.config_cache import obter_configuracao
from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.espacos import Reserva
from app.models.eventos import STATUS_EVENTO_CANCELADO
from app.models.financeiro import LancamentoContabil, PartidaContabil, TituloFinanceiro
from app.models.motores import CANCELADO, LISTA_DE_ESPERA, Inscricao
from app.services import auditoria_financeira
from app.services.contabilidade import CREDITO, DEBITO, criar_lancamento
from app.services.formato import reais

PERDA_DE_DEVOLUCAO = "PERDA_DE_DEVOLUCAO"
PEDIDO = "PEDIDO_DE_DEVOLUCAO"  # na Auditoria do título da devolução: quem pediu
CHAVE_PERCENTUAL_PADRAO = "PERCENTUAL_REEMBOLSO_CANCELAMENTO_PADRAO"
_PERCENTUAL_NA_DESCRICAO = re.compile(r"^Reembolso \((\d+(?:\.\d+)?(?:E\+\d+)?)%\) - ")  # como `gerar_reembolso` escreve (e como já escreveu: "1E+2")


def ler_percentual_padrao(texto: Optional[str]) -> Optional[Decimal]:
    """O percentual padrão escrito na configuração (com vírgula ou ponto), com duas casas como o do evento e o do espaço, ou `None` se não for um número de 0 a 100."""
    try:
        percentual = Decimal((texto or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    if not percentual.is_finite() or not 0 <= percentual <= 100:
        return None
    return abs(percentual.quantize(Decimal("0.01")))


def calcular_percentual_reembolso(
    db: Session, *, horas_ate_evento: float, prazo_horas: int, percentual_override: Optional[Decimal],
) -> Decimal:
    """Dentro do prazo (cancelou com antecedência suficiente) = reembolso total, sempre - nunca
    configurável pra baixo disso, cancelar a tempo nunca deveria custar nada. Fora do prazo usa o
    percentual configurado (por evento/espaço, ou o padrão global) - pode ser 0 (sem reembolso
    nenhum fora do prazo) até 100 (reembolso total mesmo em cima da hora, se a diretoria decidir
    assim). O padrão global que não for um número de 0 a 100 é ignorado, como se não estivesse definido."""
    if horas_ate_evento >= prazo_horas:
        return Decimal("100")
    if percentual_override is not None:
        return Decimal(percentual_override)
    return ler_percentual_padrao(obter_configuracao(db, CHAVE_PERCENTUAL_PADRAO)) or Decimal("0")


def travar_titulo(db: Session, id_titulo: Optional[int]) -> Optional[TituloFinanceiro]:
    """O título relido e seguro até o fim da operação: o que se decide sobre ele (cobrar, encerrar, devolver) vale com o que está gravado agora."""
    if id_titulo is None:
        return None
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).populate_existing().with_for_update().first()


def valor_pago(db: Session, titulo: TituloFinanceiro) -> Decimal:
    """Quanto já entrou de um título a receber. O cancelado tem saldo zero sem ter sido pago, e a dívida do renegociado passou para as parcelas: neles, quem responde é o razão (o que foi creditado, menos o que foi estornado)."""
    if titulo.status not in ("Cancelado", "Renegociado"):
        return titulo.valor_original - titulo.saldo_devedor
    ids = [titulo.id_titulo, *(p.id_titulo for p in parcelas_do_acordo(db, titulo))]
    partidas = (
        db.query(PartidaContabil.tipo_partida, PartidaContabil.valor)
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .filter(LancamentoContabil.id_titulo.in_(ids), PartidaContabil.id_conta == titulo.id_conta_contabil)
        .all()
    )
    return sum((valor if tipo == CREDITO else -valor for tipo, valor in partidas), Decimal("0"))


def negociado_com_outras_dividas(db: Session, titulo: TituloFinanceiro) -> bool:
    """A negociação juntou este título com outros: as parcelas são de todas as dívidas, e o sistema não separa quanto delas é deste."""
    return titulo.id_negociacao_origem is not None and db.query(TituloFinanceiro.id_titulo).filter(
        TituloFinanceiro.id_negociacao_origem == titulo.id_negociacao_origem, TituloFinanceiro.id_titulo != titulo.id_titulo,
    ).first() is not None


def parcelas_do_acordo(db: Session, titulo: TituloFinanceiro) -> list[TituloFinanceiro]:
    """As parcelas da negociação feita só com este título (e as da negociação de uma delas): o que entrou nelas foi pago por ele."""
    if titulo.id_negociacao_origem is None or negociado_com_outras_dividas(db, titulo):
        return []
    parcelas = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_negociacao_parcela == titulo.id_negociacao_origem).order_by(TituloFinanceiro.id_titulo).all()
    return parcelas + [neta for parcela in parcelas for neta in parcelas_do_acordo(db, parcela)]


def _cobranca_negociada(db: Session, parcela: TituloFinanceiro) -> TituloFinanceiro:
    """A cobrança que virou esta parcela, quando o acordo foi feito só com ela; senão, o próprio título."""
    titulo = parcela
    while titulo.id_negociacao_parcela is not None:
        origens = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_negociacao_origem == titulo.id_negociacao_parcela).limit(2).all()
        if len(origens) != 1:
            return parcela
        titulo = origens[0]
    return titulo


def encerrar_cobranca(db: Session, titulo: TituloFinanceiro) -> None:
    """O que falta pagar deixa de ser cobrado, também nas parcelas do acordo feito só com este título (o que já entrou continua no razão). As parcelas de um acordo com outras
    dívidas ficam como estão: quem cancela avisa a tesouraria (`negociado_com_outras_dividas`)."""
    if titulo.status == "Pendente":
        titulo.status, titulo.saldo_devedor = "Cancelado", Decimal("0")
    elif titulo.status == "Renegociado":
        for parcela in parcelas_do_acordo(db, titulo):
            parcela = travar_titulo(db, parcela.id_titulo)
            if parcela.status == "Pendente":
                parcela.status, parcela.saldo_devedor = "Cancelado", Decimal("0")
                titulo.status, titulo.saldo_devedor = "Cancelado", Decimal("0")


def devolucao_de(db: Session, titulo: TituloFinanceiro) -> Optional[TituloFinanceiro]:
    """A devolução já registrada deste título, se houver (a cancelada não conta)."""
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo_reembolso_de == titulo.id_titulo, TituloFinanceiro.status != "Cancelado").first()


def e_para_quem_opera(db: Session, devolucao: TituloFinanceiro, usuario: Usuario) -> bool:
    """A devolução é para a própria pessoa que está operando? O título diz de quem é; a cobrança do site não leva o nome do associado, e aí quem diz é a inscrição."""
    from app.services.cobranca_evento import numero_da_inscricao  # import local: aquele módulo depende deste

    eu = db.query(Associado).filter(Associado.id_usuario == usuario.id_usuario).first()
    if eu is None:
        return False
    original = db.get(TituloFinanceiro, devolucao.id_titulo_reembolso_de)
    return eu.id_associado == devolucao.id_associado or db.query(Inscricao.id_inscricao).filter(
        Inscricao.id_pessoa == eu.id_pessoa,
        (Inscricao.id_titulo_cobranca == original.id_titulo) | (Inscricao.id_inscricao == numero_da_inscricao(original.descricao)),
    ).first() is not None


def foi_pedida_por(db: Session, devolucao: TituloFinanceiro, usuario: Usuario) -> bool:
    """Quem opera é quem pediu esta devolução (cancelou a inscrição ou a reserva)? São duas pessoas: uma pede e outra registra o pagamento. A pedida pelo link do site não tem quem opera."""
    return db.query(AuditLog.id_log).filter(
        AuditLog.tabela_afetada == "titulos_financeiros", AuditLog.id_registro_afetado == devolucao.id_titulo, AuditLog.acao == PEDIDO,
        AuditLog.id_usuario == usuario.id_usuario,
    ).first() is not None


def exigir_outra_pessoa(db: Session, devolucao: TituloFinanceiro, usuario: Usuario) -> None:
    """Quem registra o pagamento da devolução não pode ser quem a recebe nem quem a pediu."""
    if e_para_quem_opera(db, devolucao, usuario):
        raise HTTPException(status_code=403, detail="Esta devolução é para você: outra pessoa do Financeiro confere e registra o pagamento.")
    if foi_pedida_por(db, devolucao, usuario):
        raise HTTPException(status_code=403, detail="Você pediu esta devolução: outra pessoa do Financeiro confere e registra o pagamento.")


def _perda_ja_registrada(db: Session, devolucao: TituloFinanceiro) -> Decimal:
    """O que os estornos anteriores já lançaram como perda desta devolução (a perda não se estorna)."""
    valores = db.query(PartidaContabil.valor).join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento).filter(
        LancamentoContabil.id_titulo == devolucao.id_titulo, LancamentoContabil.tipo_origem == PERDA_DE_DEVOLUCAO, PartidaContabil.tipo_partida == DEBITO,
    )
    return sum((valor for (valor,) in valores), Decimal("0"))


def _parte(pago: Decimal, percentual: Decimal) -> Decimal:
    return (pago * percentual / Decimal("100")).quantize(Decimal("0.01"))


def gerar_reembolso(
    db: Session, *, titulo_original: TituloFinanceiro, percentual: Decimal, motivo: str, id_usuario: Optional[int] = None,
) -> Optional[TituloFinanceiro]:
    """Um pagamento gera no máximo uma devolução: com o título seguro, a segunda tentativa (clique duplo, inscrição reativada e cancelada outra vez) não registra nada."""
    titulo_original = travar_titulo(db, titulo_original.id_titulo)
    if percentual <= 0 or devolucao_de(db, titulo_original) is not None:
        return None
    valor_reembolso = _parte(valor_pago(db, titulo_original), percentual)
    if valor_reembolso <= 0:
        return None

    reembolso = TituloFinanceiro(
        tipo_titulo="A Pagar", id_conta_contabil=titulo_original.id_conta_contabil,
        id_associado=titulo_original.id_associado,
        descricao=f"Reembolso ({percentual:f}%) - {motivo} - título original #{titulo_original.id_titulo}",
        valor_original=valor_reembolso, saldo_devedor=valor_reembolso,
        data_vencimento=datetime.utcnow(), status="Pendente",
        id_titulo_reembolso_de=titulo_original.id_titulo,
    )
    db.add(reembolso)
    db.flush()  # quem cancela grava a devolução junto com o cancelamento
    registrar_auditoria(
        db, db.get(Usuario, id_usuario) if id_usuario else None, "titulos_financeiros", PEDIDO, id_registro_afetado=reembolso.id_titulo,
        dados_depois={"valor": str(valor_reembolso), "id_titulo_original": titulo_original.id_titulo}, confirmar=False,
    )
    return reembolso


def _foi_cancelado(db: Session, id_titulo: int) -> bool:
    """O título é a cobrança de uma inscrição, de um evento ou de uma reserva que foi cancelada, ou de quem voltou para a lista de espera: sem vaga, não deve."""
    from app.services.reservas import CANCELADA
    from app.services.status_do_evento import evento_do_contexto  # import local: aquele módulo depende deste

    if db.query(Reserva.id_reserva).filter(Reserva.id_titulo_cobranca == id_titulo, Reserva.status == CANCELADA).first():
        return True
    for status, contexto_tipo, id_contexto in db.query(Inscricao.status, Inscricao.contexto_tipo, Inscricao.id_contexto).filter(Inscricao.id_titulo_cobranca == id_titulo):
        evento = evento_do_contexto(db, contexto_tipo, id_contexto)
        if status in (CANCELADO, LISTA_DE_ESPERA) or (evento is not None and evento.status == STATUS_EVENTO_CANCELADO):
            return True
    return False


def acompanhar_estorno(
    db: Session, *, cobranca: TituloFinanceiro, lancamento: LancamentoContabil, valor: Decimal, motivo: str, id_usuario: Optional[int], ip_origem: Optional[str] = None,
    id_conta_perda: Optional[int] = None,
) -> dict:
    """O pagamento (`lancamento`, que quitou `valor`) de uma inscrição ou reserva já cancelada vai ser estornado: ninguém volta a dever por ela, e a devolução passa a ser só do que
    ficou pago, com o percentual que valeu no cancelamento (zero = devolução cancelada). Se já saiu mais do que isso, o estorno é recusado, a não ser com `id_conta_perda` (quem chama
    confere que é o Presidente): o que saiu a mais vira perda nessa conta, e o que faltava devolver não sai mais. Quem chama já travou a cobrança; a devolução é travada
    depois dela, sempre nesta ordem. Devolve o que mudou, ou vazio se nada foi cancelado (aí o estorno segue a regra de todo título). Não confirma a transação.
    O pagamento de uma parcela segue a cobrança que foi negociada."""
    da_inscricao = _cobranca_negociada(db, cobranca)
    if da_inscricao is not cobranca:
        da_inscricao = travar_titulo(db, da_inscricao.id_titulo)
    devolucao = devolucao_de(db, da_inscricao)
    if devolucao is None and not _foi_cancelado(db, da_inscricao.id_titulo):
        return {}
    usuario = db.get(Usuario, id_usuario) if id_usuario else None
    origem = {"id_lancamento_estornado": lancamento.id_lancamento, "motivo": motivo}
    pago_antes = valor_pago(db, da_inscricao)
    pago = max(Decimal("0.00"), pago_antes - valor)
    mudou: dict = {"cobranca_encerrada": cobranca.id_titulo}

    if devolucao is not None:
        devolucao = travar_titulo(db, devolucao.id_titulo)
        percentual = _PERCENTUAL_NA_DESCRICAO.match(devolucao.descricao or "")
        if percentual is None:
            raise HTTPException(status_code=409, detail="Não foi possível achar o percentual da devolução deste pagamento. Nada foi estornado: avise o suporte do sistema.")
        ja_saiu = devolucao.valor_original - devolucao.saldo_devedor
        a_devolver = _parte(pago, Decimal(percentual.group(1)))
        perda = max(Decimal("0"), ja_saiu - a_devolver - _perda_ja_registrada(db, devolucao))
        if perda > 0 and id_conta_perda is None:
            raise HTTPException(
                status_code=409,
                detail=f"A devolução deste pagamento (título nº {devolucao.id_titulo}) já foi paga{' em parte' if devolucao.saldo_devedor > 0 else ''}: saíram {reais(ja_saiu)}, e sem "
                       f"este pagamento a devolução é de {reais(a_devolver)}. Se o dinheiro dela não saiu do banco, estorne antes o pagamento dela e depois "
                       "este lançamento. Se saiu, só o Presidente registra a perda. Nada foi estornado.",
            )
        auditoria_financeira.exigir_titulo_destravado(db, devolucao.id_titulo, f"mudar a devolução (título nº {devolucao.id_titulo}) que nasceu deste pagamento")
        antes = {"status": devolucao.status, "valor": str(devolucao.valor_original)}
        devolucao.saldo_devedor = max(Decimal("0"), a_devolver - ja_saiu)
        if a_devolver > 0 or ja_saiu > 0:
            devolucao.valor_original = max(a_devolver, ja_saiu)
            devolucao.status = "Pendente" if devolucao.saldo_devedor > 0 else "Pago"
        else:
            devolucao.status = "Cancelado"
        registrar_auditoria(
            db, usuario, "titulos_financeiros", "UPDATE" if a_devolver > 0 else "CANCELAMENTO", id_registro_afetado=devolucao.id_titulo,
            dados_antes=antes, dados_depois={"status": devolucao.status, "valor": str(a_devolver), **origem}, ip_origem=ip_origem, confirmar=False,
        )
        mudou["devolucao_ajustada"] = {"id_titulo": devolucao.id_titulo, "valor": str(a_devolver)}
        if perda > 0:
            centro = next((p.id_centro_custo for p in lancamento.partidas if p.id_conta == cobranca.id_conta_contabil), None)
            registrado = criar_lancamento(
                db, historico=f"Perda: a devolução (título nº {devolucao.id_titulo}) já tinha sido paga, e o pagamento que ela devolvia não valia: {motivo}",
                tipo_origem=PERDA_DE_DEVOLUCAO, id_titulo=devolucao.id_titulo, id_usuario=id_usuario,
                partidas=[(id_conta_perda, DEBITO, perda, centro), (devolucao.id_conta_contabil, CREDITO, perda, centro)],
            )
            mudou["perda"] = {"id_lancamento": registrado.id_lancamento, "valor": str(perda)}
            registrar_auditoria(
                db, usuario, "titulos_financeiros", "PERDA", id_registro_afetado=devolucao.id_titulo, dados_antes=antes,
                dados_depois={**mudou["perda"], **origem}, ip_origem=ip_origem, confirmar=False,
            )

    antes = {"status": cobranca.status, "valor_pago": str(pago_antes)}
    cobranca.status, cobranca.saldo_devedor = "Cancelado", Decimal("0")
    registrar_auditoria(
        db, usuario, "titulos_financeiros", "ESTORNO", id_registro_afetado=cobranca.id_titulo,
        dados_antes=antes, dados_depois={"status": cobranca.status, "valor_pago": str(pago), **origem}, ip_origem=ip_origem, confirmar=False,
    )
    return mudou
