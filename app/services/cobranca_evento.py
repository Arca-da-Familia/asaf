"""v4.9 (FASE 4) - cobrança de inscrição de evento: compõe faixa de preço vigente (por categoria/
data) → cupom → isenção justificada, nessa ordem, e gera o título "A Receber" que
fica ligado à inscrição (`Inscricao.id_titulo_cobranca`). Nada aqui grava sozinho: a cobrança
vale junto com a inscrição ou não vale (app/services/vagas.py::tudo_ou_nada).
Evento sem `valor_base` continua gratuito, comportamento preservado - nenhum caminho de
inscrição cobra nada a mais do que antes desta versão."""
import re
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.associados import Associado
from app.models.eventos import STATUS_EVENTO_CANCELADO, Evento
from app.models.financeiro import TituloFinanceiro
from app.models.financeiro_evento import IsencaoTaxaContexto
from app.models.motores import AUSENTE, CONFIRMADO, PRE_INSCRITO, PRESENTE, Inscricao
from app.services import cupons as servico_cupons
from app.services import divida_de_quem_saiu
from app.services import isencoes_taxa
from app.services import precos_evento
from app.services import reembolso_cancelamento
from app.services import status_do_evento as servico_status_do_evento
from app.services import vagas as servico_vagas
from app.services.categoria_associado import ATIVO_INADIMPLENTE, calcular_categoria, recalcular_categoria_associado
from app.services.formato import reais

CONTEXTO_EVENTO = "Evento"
_NUMERO_DA_INSCRICAO = re.compile(r"^Inscrição pelo site nº (\d+) |\(inscrição nº (\d+)\)$")


def _associado_da_pessoa(db: Session, id_pessoa: int) -> Optional[Associado]:
    return db.query(Associado).filter(Associado.id_pessoa == id_pessoa).first()


def _tem_preco_de_associado(db: Session, id_pessoa: int) -> bool:
    """Quem saiu e quem está em atraso pagam como a comunidade externa (decisão do Presidente, 30/12/2026). A vaga (cota) continua a de associado."""
    associado = _associado_da_pessoa(db, id_pessoa)
    return associado is not None and associado.status_arrolamento != "Desligado" and calcular_categoria(db, associado.id_associado) != ATIVO_INADIMPLENTE


def calcular_valor_inscricao(
    db: Session, *, evento: Evento, id_pessoa: int, categoria_preco: Optional[str] = None,
    codigo_cupom: Optional[str] = None, pelo_site: bool = False,
) -> dict:
    if evento.valor_base is None:
        return {"valor_final": Decimal("0"), "categoria": None, "cupom": None, "percentual_isencao": Decimal("0")}

    categoria = categoria_preco or servico_vagas.categoria_da_inscricao(db, id_pessoa=id_pessoa, pelo_site=pelo_site)
    if categoria == servico_vagas.CATEGORIA_ASSOCIADO and not _tem_preco_de_associado(db, id_pessoa):
        categoria = servico_vagas.CATEGORIA_COMUNIDADE_EXTERNA
    valor = precos_evento.valor_vigente_evento(db, id_evento=evento.id_evento, categoria=categoria)
    if valor is None:
        valor = evento.valor_base

    cupom = None
    if codigo_cupom:
        valor, cupom = servico_cupons.validar_e_aplicar_cupom(
            db, contexto_tipo=CONTEXTO_EVENTO, id_contexto=evento.id_evento, codigo=codigo_cupom, valor_base=valor,
        )

    percentual = Decimal("0")
    if not (pelo_site and _associado_da_pessoa(db, id_pessoa)):  # a isenção de um associado vale na inscrição feita com o login dele ou pela secretaria
        percentual = isencoes_taxa.percentual_isento(db, contexto_tipo=CONTEXTO_EVENTO, id_contexto=evento.id_evento, id_pessoa=id_pessoa)
    valor_final = (valor * (Decimal("100") - percentual) / Decimal("100")).quantize(Decimal("0.01"))
    return {"valor_final": max(Decimal("0"), valor_final), "categoria": categoria, "cupom": cupom, "percentual_isencao": percentual}


def cobrar_inscricao(db: Session, *, evento: Evento, inscricao: Inscricao, codigo_cupom: Optional[str] = None) -> Optional[TituloFinanceiro]:
    """A cobrança de quem passa a ocupar uma vaga, por qualquer caminho: a inscrição, a chamada da lista de espera, a espera confirmada pela secretaria e a inscrição cancelada que
    volta. Quem está na lista de espera não é cobrado (a vaga ainda não é dele); o preço é o do momento em que a vaga passa a ser dele. Quem já pagou por esta inscrição, e não
    recebeu a devolução, não é cobrado outra vez. Devolve a cobrança nova, ou `None`. O cupom é conferido também para quem vai para a fila (código errado é avisado na hora), mas
    só gasta uso de quem é cobrado. Do associado falecido nada é cobrado. O evento e as sessões dele cobram um valor só: quem já tem a cobrança em uma não é cobrado nas outras (decisão do Presidente, 30/12/2026)."""
    if evento.status == STATUS_EVENTO_CANCELADO:
        return None
    if inscricao.status not in (PRE_INSCRITO, CONFIRMADO):
        if evento.valor_base is not None and codigo_cupom:
            servico_cupons.obter_cupom_valido(db, contexto_tipo=CONTEXTO_EVENTO, id_contexto=evento.id_evento, codigo=codigo_cupom)
        return None

    associado = _associado_da_pessoa(db, inscricao.id_pessoa)
    if associado is not None and divida_de_quem_saiu.faleceu(db, associado.id_associado):
        return None

    anterior = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    if anterior is not None and reembolso_cancelamento.devolucao_de(db, anterior) is None:
        pago = reembolso_cancelamento.valor_pago(db, anterior)
        if pago > 0:
            if anterior.status == "Cancelado":  # pagou uma parte antes de cancelar: volta a dever só o que falta
                anterior.saldo_devedor = max(Decimal("0"), anterior.valor_original - pago)
                anterior.status = "Pendente" if anterior.saldo_devedor > 0 else "Pago"
            return None
        if anterior.status == "Renegociado":
            return None  # a dívida continua nas parcelas da negociação
        reembolso_cancelamento.encerrar_cobranca(db, anterior)
        inscricao.id_titulo_cobranca = None

    if any(_cobranca_que_vale(db, outra) for outra in _outras_da_mesma_pessoa(db, evento, inscricao)):
        return None
    calculo = calcular_valor_inscricao(
        db, evento=evento, id_pessoa=inscricao.id_pessoa, codigo_cupom=codigo_cupom, pelo_site=inscricao.token_cancelamento is not None,
    )
    return gerar_titulo_inscricao(db, evento=evento, inscricao=inscricao, id_pessoa=inscricao.id_pessoa, valor=calculo["valor_final"])


def _outras_da_mesma_pessoa(db: Session, evento: Evento, inscricao: Inscricao) -> list[Inscricao]:
    """As outras inscrições dela, com vaga, no evento e nas sessões. A feita pelo site não se mistura com a do painel: lá ninguém provou de quem é o CPF."""
    return [
        i for i in servico_status_do_evento.inscricoes_do_evento(db, evento, (PRE_INSCRITO, CONFIRMADO, PRESENTE, AUSENTE))
        if i.id_pessoa == inscricao.id_pessoa and i.id_inscricao != inscricao.id_inscricao and bool(i.token_cancelamento) == bool(inscricao.token_cancelamento)
    ]


def _cobranca_que_vale(db: Session, inscricao: Inscricao) -> Optional[TituloFinanceiro]:
    """A cobrança desta inscrição, se não foi cancelada nem devolvida."""
    titulo = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    return titulo if titulo is not None and titulo.status != "Cancelado" and reembolso_cancelamento.devolucao_de(db, titulo) is None else None


def passar_cobranca_adiante(db: Session, inscricao: Inscricao) -> None:
    """Quem sai do evento (ou de uma sessão) e continua em outra parte dele não recebe de volta nem é cobrado de novo: a cobrança passa para a inscrição que ficou. Chamar antes de
    devolver e de encerrar."""
    evento = servico_status_do_evento.evento_do_contexto(db, inscricao.contexto_tipo, inscricao.id_contexto)
    if evento is None or evento.status == STATUS_EVENTO_CANCELADO:
        return
    ficaram = _outras_da_mesma_pessoa(db, evento, inscricao)
    if not ficaram or any(_cobranca_que_vale(db, i) for i in ficaram) or (titulo := _cobranca_que_vale(db, inscricao)) is None:
        return
    ficaram[0].id_titulo_cobranca, inscricao.id_titulo_cobranca = titulo.id_titulo, None
    db.flush()


def conceder_isencao(
    db: Session, *, evento: Evento, id_pessoa: int, motivo: str, percentual_isencao: Decimal, id_usuario_aprovador: Optional[int] = None,
) -> tuple[IsencaoTaxaContexto, str]:
    """A isenção vale também para quem já está inscrito: a cobrança que ainda não foi paga é trocada por outra com o valor novo (ou some, na isenção de 100%), mantendo o preço e o
    cupom do dia da inscrição. Devolve a isenção e o que a secretaria precisa saber sobre a cobrança (texto vazio se não havia nenhuma)."""
    contexto = {"contexto_tipo": CONTEXTO_EVENTO, "id_contexto": evento.id_evento, "id_pessoa": id_pessoa}
    recados = []
    with servico_vagas.tudo_ou_nada(db):
        evento = servico_status_do_evento.travar_evento(db, CONTEXTO_EVENTO, evento.id_evento)
        antes = isencoes_taxa.percentual_isento(db, **contexto)
        isencao = isencoes_taxa.conceder_isencao(db, **contexto, motivo=motivo, percentual_isencao=percentual_isencao, id_usuario_aprovador=id_usuario_aprovador, gravar=False)
        depois = isencoes_taxa.percentual_isento(db, **contexto)
        inscricoes = [i for i in servico_status_do_evento.inscricoes_do_evento(db, evento, (PRE_INSCRITO, CONFIRMADO, PRESENTE, AUSENTE)) if i.id_pessoa == id_pessoa]
        for inscricao in inscricoes if depois > antes else []:
            titulo = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
            if titulo is None or titulo.status in ("Cancelado", "Renegociado"):
                continue
            if inscricao.token_cancelamento and _associado_da_pessoa(db, id_pessoa):
                recados.append("A inscrição foi feita pelo site, sem conferir a identidade, e a cobrança dela não mudou: se foi a própria pessoa, cancele e refaça a inscrição pelo painel.")
                continue
            if reembolso_cancelamento.valor_pago(db, titulo) > 0:
                recados.append("Esta pessoa já pagou a inscrição (ou uma parte), e a cobrança não mudou: trate a devolução com a tesouraria.")
                continue
            novo_valor = (titulo.valor_original * (Decimal("100") - depois) / (Decimal("100") - antes)).quantize(Decimal("0.01"))
            reembolso_cancelamento.encerrar_cobranca(db, titulo)
            inscricao.id_titulo_cobranca = None
            nova = gerar_titulo_inscricao(db, evento=evento, inscricao=inscricao, id_pessoa=id_pessoa, valor=novo_valor)
            recados.append(f"A cobrança desta pessoa passou para {reais(nova.valor_original)}." if nova else "A cobrança desta pessoa foi cancelada.")
    atualizar_situacao_dos_associados(db, inscricoes)
    return isencao, " ".join(recados)



def encerrar_cobranca_da_inscricao(db: Session, inscricao: Inscricao) -> None:
    """A inscrição foi cancelada ou voltou à lista de espera: ninguém fica devendo por ela (quem volta a ter vaga deve só o que falta, `cobrar_inscricao`). A devolução do que já
    foi pago é registrada ANTES (ela olha quanto entrou)."""
    titulo = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    if titulo is not None:
        reembolso_cancelamento.encerrar_cobranca(db, titulo)


def reabrir_cobranca_da_inscricao(db: Session, *, evento: Evento, inscricao: Inscricao) -> None:
    """O evento que a ASAF tinha cancelado voltou: a cobrança encerrada com ele volta a valer, com o que falta pagar e o vencimento na data do evento. Não volta a de quem já teve a
    devolução registrada, nem a de associado desligado."""
    titulo = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    if titulo is None or titulo.status != "Cancelado" or reembolso_cancelamento.devolucao_de(db, titulo) is not None:
        return
    titulo.saldo_devedor = max(Decimal("0"), titulo.valor_original - reembolso_cancelamento.valor_pago(db, titulo))
    if titulo.id_associado and db.query(Associado.status_arrolamento).filter(Associado.id_associado == titulo.id_associado).scalar() == "Desligado":
        return
    titulo.status = "Pendente" if titulo.saldo_devedor > 0 else "Pago"
    titulo.data_vencimento = evento.data_hora_inicio


def _ainda_deve(db: Session, titulo: TituloFinanceiro) -> Decimal:
    """A cobrança que a saída da associação encerrou guarda o que faltava pagar: ninguém a cobra mais, mas a inscrição não está paga. Quem cancela a inscrição zera o saldo."""
    if titulo.status == "Renegociado":  # a dívida continua nas parcelas do acordo, até a última
        parcelas = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_negociacao_parcela == titulo.id_negociacao_origem).all()
        return sum((_ainda_deve(db, p) for p in parcelas), Decimal("0"))
    return titulo.saldo_devedor if titulo.status in ("Pendente", "Cancelado") else Decimal("0")


def falta_pagar(db: Session, evento: Evento, id_pessoa: int) -> Decimal:
    """O que a pessoa ainda deve pela inscrição no evento e nas sessões. A do site e a do painel contam separadas, e basta uma estar paga: quem digitou no site o CPF de outra
    pessoa não a deixa na porta."""
    grupos: dict[bool, Decimal] = {}
    for inscricao in servico_status_do_evento.inscricoes_do_evento(db, evento, (PRE_INSCRITO, CONFIRMADO, PRESENTE, AUSENTE)):
        if inscricao.id_pessoa == id_pessoa:
            titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == inscricao.id_titulo_cobranca).first() if inscricao.id_titulo_cobranca else None
            pelo_site = bool(inscricao.token_cancelamento)
            grupos[pelo_site] = grupos.get(pelo_site, Decimal("0")) + (_ainda_deve(db, titulo) if titulo is not None else Decimal("0"))
    return min(grupos.values(), default=Decimal("0"))


def valor_pago_sem_devolucao(db: Session, inscricao: Inscricao) -> Decimal:
    """O que já entrou por esta inscrição e ainda não tem devolução registrada."""
    titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == inscricao.id_titulo_cobranca).first() if inscricao.id_titulo_cobranca else None
    if titulo is None or reembolso_cancelamento.devolucao_de(db, titulo) is not None:
        return Decimal("0")
    return reembolso_cancelamento.valor_pago(db, titulo)


def cobranca_para_auditoria(db: Session, inscricao: Inscricao) -> dict:
    """A cobrança da inscrição como a Auditoria guarda: o título, o valor e a situação (por ela se acha quanto foi cobrado e o que foi encerrado)."""
    titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == inscricao.id_titulo_cobranca).first() if inscricao.id_titulo_cobranca else None
    if titulo is None:
        return {"id_titulo_cobranca": None}
    return {"id_titulo_cobranca": titulo.id_titulo, "valor_cobrado": str(titulo.valor_original), "situacao_da_cobranca": titulo.status}


def atualizar_situacao_dos_associados(db: Session, inscricoes: list[Inscricao]) -> None:
    """Depois de gravar: a cobrança que foi encerrada (ou voltou) pode mudar a situação do associado (em dia ou inadimplente)."""
    ids_titulos = [i.id_titulo_cobranca for i in inscricoes if i.id_titulo_cobranca is not None]
    ids_associados = {
        id_associado for (id_associado,) in db.query(TituloFinanceiro.id_associado).filter(TituloFinanceiro.id_titulo.in_(ids_titulos), TituloFinanceiro.id_associado.isnot(None))
    } if ids_titulos else set()
    for id_associado in sorted(ids_associados):
        recalcular_categoria_associado(db, id_associado)


def numero_da_inscricao(descricao: Optional[str]) -> Optional[int]:
    """A inscrição escrita na descrição da cobrança por `gerar_titulo_inscricao` (as de antes de 12/2026 não têm o número)."""
    achado = _NUMERO_DA_INSCRICAO.search(descricao or "")
    return int(achado[1] or achado[2]) if achado else None


def gerar_titulo_inscricao(
    db: Session, *, evento: Evento, inscricao: Inscricao, id_pessoa: int, valor: Decimal, id_usuario: Optional[int] = None,
) -> Optional[TituloFinanceiro]:
    """`valor` zerado (evento gratuito, ou isenção/cupom que zerou o preço) nunca gera título -
    cobrar R$ 0,00 é só ruído no financeiro. A inscrição feita no site com o CPF de um associado gera a
    cobrança sem o nome dele no financeiro: ninguém conferiu que foi ele, e dívida em nome de associado
    muda a situação dele. O número da inscrição vai na descrição: por ele a secretaria acha a inscrição, e o
    fechamento acha a cobrança antiga de quem desistiu com devolução e voltou (`numero_da_inscricao`)."""
    if valor <= 0:
        return None
    if not evento.id_conta_contabil_receita:
        raise HTTPException(status_code=400, detail="Este evento cobra inscrição mas não tem conta contábil de receita configurada.")

    from app.models.pessoas import Pessoa

    associado = _associado_da_pessoa(db, id_pessoa)
    if associado and inscricao.token_cancelamento:
        associado = None
        descricao = f"Inscrição pelo site nº {inscricao.id_inscricao} (CPF de associado, identidade não conferida) em '{evento.titulo}'"
    else:
        pessoa = db.query(Pessoa).filter(Pessoa.id_pessoa == id_pessoa).first()
        descricao = f"Inscrição de {pessoa.nome_completo if pessoa else 'participante'} em '{evento.titulo}' (inscrição nº {inscricao.id_inscricao})"
    titulo = TituloFinanceiro(
        tipo_titulo="A Receber", id_conta_contabil=evento.id_conta_contabil_receita,
        id_associado=associado.id_associado if associado else None,
        descricao=descricao,
        valor_original=valor, saldo_devedor=valor, data_vencimento=evento.data_hora_inicio, status="Pendente",
    )
    db.add(titulo)
    db.flush()
    inscricao.id_titulo_cobranca = titulo.id_titulo
    db.flush()
    return titulo
