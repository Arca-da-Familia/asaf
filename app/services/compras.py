"""v3.3 (FASE 3) - fluxo solicitação → cotação (quando acima de valor configurado) → aprovação
por alçada → pagamento → conciliação. Segregação de funções ("quem solicita nunca aprova a
própria solicitação") e conflito de interesse (`DeclaracaoConflitoInteresse`) checados aqui, no
endpoint - nunca por convenção. Pagamento/conciliação reaproveitam `TituloFinanceiro`/
`baixar_titulo` (v3.0) - uma compra aprovada só gera o título "A Pagar" de sempre."""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import and_, distinct, func, or_
from sqlalchemy.orm import Session

from app.config_cache import obter_configuracao
from app.models.associados import Associado
from app.models.compras import AlcadaAprovacao, AprovacaoCompra, CotacaoCompra, DelegacaoAprovacao, SolicitacaoCompra
from app.models.core import Catalogo, OpcaoCatalogo
from app.models.financeiro import CentroDeCusto, Fornecedor, LancamentoContabil, TituloFinanceiro
from app.models.mandatos import DeclaracaoConflitoInteresse, Mandato
from app.models.pessoas import Pessoa
from app.services.calendario import fuso_da_associacao, instante_local
from app.services.mandatos import mandatos_vigentes_do_associado
from app.services.formato import reais

_VALOR_MINIMO_COTACAO_PADRAO = Decimal("1000")
_QUANTIDADE_MINIMA_COTACOES = 2


def _valor_minimo_cotacao(db: Session) -> Decimal:
    valor = obter_configuracao(db, "VALOR_MINIMO_EXIGE_COTACAO", str(_VALOR_MINIMO_COTACAO_PADRAO))
    try:
        return Decimal(valor)
    except Exception:
        return _VALOR_MINIMO_COTACAO_PADRAO


def _recusa_sem_alcada(valor: Decimal) -> str:
    return f"Nenhuma alçada de aprovação configurada para o valor {reais(valor)} - cadastre uma faixa em Alçadas de Aprovação antes de prosseguir."


def _alcadas_ativas(db: Session) -> list[AlcadaAprovacao]:
    return db.query(AlcadaAprovacao).filter(AlcadaAprovacao.ativo.is_(True)).order_by(AlcadaAprovacao.valor_minimo.desc(), AlcadaAprovacao.id_alcada).all()


def _alcada_entre(alcadas_ativas: list[AlcadaAprovacao], valor: Decimal) -> Optional[AlcadaAprovacao]:
    """A faixa que vale para o valor, entre as ativas já em ordem (`_alcadas_ativas`): a de valor mínimo MAIOR que cobre o valor (quando duas faixas se
    sobrepõem, vale a que começa mais alto; se começam no mesmo valor, a cadastrada primeiro; a régua da tela de Alçadas mostra a sobreposição)."""
    for alcada in alcadas_ativas:
        if alcada.valor_minimo <= valor and (alcada.valor_maximo is None or alcada.valor_maximo >= valor):
            return alcada
    return None


def alcada_aplicavel(db: Session, valor: Decimal) -> AlcadaAprovacao:
    alcada = _alcada_entre(_alcadas_ativas(db), valor)
    if not alcada:
        raise HTTPException(status_code=400, detail=_recusa_sem_alcada(valor))
    return alcada


def _associado_do_usuario(db: Session, id_usuario: int) -> Optional[Associado]:
    return db.query(Associado).filter(Associado.id_usuario == id_usuario).first()


def _cargos_vigentes(db: Session, id_associado: int) -> set[str]:
    return {m.cargo_codigo for m in mandatos_vigentes_do_associado(db, id_associado)}


@dataclass
class Aprovador:
    """v9.6f - o que decide se uma pessoa pode assinar uma compra, lido UMA vez (a lista do quadro de Compras pergunta "posso aprovar?" para cada pedido do
    mês): o associado dela, os cargos em mandato vigente, as delegações que valem AGORA (só dentro do período: `data_inicio <= agora <= data_fim`) com os
    cargos de quem delegou, e as declarações de conflito de interesse ativas, dela e de quem lhe delegou. A regra em si continua uma só, em `_pode_aprovar`."""
    id_usuario: int
    id_associado: Optional[int] = None
    cargos: set[str] = field(default_factory=set)
    delegacoes: list[tuple[int, int, set[str]]] = field(default_factory=list)  # (delegação, quem delegou, os cargos de quem delegou)
    conflitos: dict[int, set[Optional[int]]] = field(default_factory=dict)  # de cada pessoa, os fornecedores que declarou (None = qualquer fornecedor)

    def ha_conflito(self, id_associado: int, id_fornecedor: Optional[int]) -> bool:
        return not self.conflitos.get(id_associado, set()).isdisjoint({None, id_fornecedor})


def ler_aprovador(db: Session, id_usuario: int) -> Aprovador:
    associado = _associado_do_usuario(db, id_usuario)
    if not associado:
        return Aprovador(id_usuario=id_usuario)
    agora = datetime.utcnow()
    delegacoes = (
        db.query(DelegacaoAprovacao)
        .filter(
            DelegacaoAprovacao.id_associado_delegado == associado.id_associado,
            DelegacaoAprovacao.data_inicio <= agora, DelegacaoAprovacao.data_fim >= agora,
        )
        .order_by(DelegacaoAprovacao.id_delegacao.desc())  # com mais de uma que sirva, a assinatura usa a mais recente
        .all()
    )
    conflitos: dict[int, set[Optional[int]]] = {}
    for d in db.query(DeclaracaoConflitoInteresse).filter(
        DeclaracaoConflitoInteresse.id_associado.in_({associado.id_associado, *(d.id_associado_delegante for d in delegacoes)}),
        DeclaracaoConflitoInteresse.ativa.is_(True),
    ):
        conflitos.setdefault(d.id_associado, set()).add(d.id_fornecedor)
    return Aprovador(
        id_usuario=id_usuario, id_associado=associado.id_associado, cargos=_cargos_vigentes(db, associado.id_associado),
        delegacoes=[(d.id_delegacao, d.id_associado_delegante, _cargos_vigentes(db, d.id_associado_delegante)) for d in delegacoes], conflitos=conflitos,
    )


def _opcoes_de_cargo(db: Session) -> list[tuple[str, Optional[str]]]:
    return (
        db.query(OpcaoCatalogo.codigo, OpcaoCatalogo.rotulo).join(Catalogo, Catalogo.id_catalogo == OpcaoCatalogo.id_catalogo)
        .filter(Catalogo.chave == "titulo_cargo").order_by(OpcaoCatalogo.ordem, OpcaoCatalogo.id_opcao).all()
    )


def _lista_dos_cargos(db: Session, codigos: set[str], opcoes: Optional[list[tuple[str, Optional[str]]]] = None) -> list[str]:
    """v9.3r (nada de nome técnico na tela): os cargos de uma alçada pelo NOME da lista das Configurações ("Presidente", "1º Tesoureiro"), na ordem da
    lista (a do Estatuto) - antes a recusa mostrava o código ("PRESIDENTE, TESOUREIRO"). Código que a lista não tem fica como está. `opcoes` (v9.6f): a
    lista já lida, para quem dá nome aos cargos de vários pedidos de uma vez."""
    if opcoes is None:
        opcoes = _opcoes_de_cargo(db)
    nomes = [rotulo or codigo for codigo, rotulo in opcoes if codigo in codigos]
    conhecidos = {codigo for codigo, _ in opcoes}
    return nomes + sorted(c for c in codigos if c not in conhecidos)


def _nomes_dos_cargos(db: Session, codigos: set[str], opcoes: Optional[list[tuple[str, Optional[str]]]] = None) -> str:
    """Os cargos numa frase só ("Presidente, 1º Tesoureiro"), para as recusas e a Visão geral."""
    return ", ".join(_lista_dos_cargos(db, codigos, opcoes))


def leitor_de_cargos(
    db: Session, ids_associados: Iterable[Optional[int]], opcoes: Optional[list[tuple[str, Optional[str]]]] = None,
) -> Callable[[Optional[int], Optional[datetime]], Optional[str]]:
    """v9.6f - "nome e cargo" (resposta do Presidente, 30/12/2026): quem pede, assina ou delega aparece com o cargo que tinha NAQUELE dia; o mandato que
    termina depois não apaga o cargo do que já foi feito. Lê os mandatos de todos de uma vez; sem mandato no dia, não há cargo (None)."""
    if opcoes is None:
        opcoes = _opcoes_de_cargo(db)
    mandatos: dict[int, list[Mandato]] = {}
    for m in db.query(Mandato).filter(Mandato.id_associado.in_({i for i in ids_associados if i})):
        mandatos.setdefault(m.id_associado, []).append(m)

    def cargo(id_associado: Optional[int], quando: Optional[datetime]) -> Optional[str]:
        return _nomes_dos_cargos(db, {m.cargo_codigo for m in mandatos.get(id_associado, []) if m.vigente(quando)}, opcoes) or None

    return cargo


_JA_ASSINOU = "Este usuário já aprovou esta solicitação."


@dataclass
class Assinaturas:
    """O que já foi assinado numa compra. `titulares` são as pessoas cujo PODER as assinaturas usaram (na delegação, quem delegou): é por elas que se
    conta, porque quem delega e quem recebe a delegação valem uma assinatura só. O poder de quem pediu a compra nunca conta."""
    id_associado_de_quem_pediu: Optional[int]
    dadas: list[AprovacaoCompra] = field(default_factory=list)
    titulares: set[int] = field(default_factory=set)


@dataclass
class Decisao:
    pode: bool
    motivo: Optional[str] = None  # por que não pode
    assina: bool = False  # se `pode` e não assina, as assinaturas dadas já bastam para a faixa de agora, e a pessoa só conclui
    id_delegacao: Optional[int] = None  # a delegação que a assinatura usa


def _exigidas(alcada: AlcadaAprovacao) -> int:
    return 2 if alcada.exige_dupla_assinatura else 1


def _ler_assinaturas(db: Session, solicitacoes: list[SolicitacaoCompra]) -> dict[int, Assinaturas]:
    """As assinaturas de cada pedido, da mais antiga para a mais nova, lidas de uma vez."""
    associado_do_usuario = dict(
        db.query(Associado.id_usuario, Associado.id_associado)
        .filter(Associado.id_usuario.in_({s.id_usuario_solicitante for s in solicitacoes if s.id_usuario_solicitante})).all()
    )
    lidas = {s.id_solicitacao: Assinaturas(associado_do_usuario.get(s.id_usuario_solicitante)) for s in solicitacoes}
    for aprovacao, id_delegante in (
        db.query(AprovacaoCompra, DelegacaoAprovacao.id_associado_delegante)
        .outerjoin(DelegacaoAprovacao, DelegacaoAprovacao.id_delegacao == AprovacaoCompra.id_delegacao_usada)
        .filter(AprovacaoCompra.id_solicitacao.in_(lidas)).order_by(AprovacaoCompra.data_aprovacao, AprovacaoCompra.id_aprovacao)
    ):
        do_pedido = lidas[aprovacao.id_solicitacao]
        do_pedido.dadas.append(aprovacao)
        titular = id_delegante or aprovacao.id_associado_creditado
        if titular is not None and titular != do_pedido.id_associado_de_quem_pediu:
            do_pedido.titulares.add(titular)
    return lidas


def _pode_aprovar(
    db: Session, *, aprovador: Aprovador, solicitacao: SolicitacaoCompra, alcada: AlcadaAprovacao, assinaturas: Assinaturas,
    opcoes_de_cargo: Optional[list[tuple[str, Optional[str]]]] = None,
) -> Decisao:
    """A regra é esta, e só esta: aprovar, a Visão geral (e o número do menu) e o "posso aprovar" da lista passam por aqui."""
    if aprovador.id_usuario == solicitacao.id_usuario_solicitante:
        return Decisao(False, "Quem solicitou a compra não pode aprová-la (segregação de funções).")
    if aprovador.id_associado is None:
        return Decisao(False, "Aprovador não está vinculado a um associado com mandato.")
    if aprovador.ha_conflito(aprovador.id_associado, solicitacao.id_fornecedor):
        return Decisao(False, "Aprovador tem declaração de conflito de interesse ativa envolvendo este fornecedor - use outro aprovador.")

    # os poderes que a pessoa tem para esta faixa, cada um com o titular e a delegação: primeiro o do próprio cargo; depois os recebidos por delegação
    # temporária (v3.3 - ex.: tesoureiro de férias delega ao vice). Quem de fato aprovou fica sempre registrado
    cargos_autorizados = set(alcada.cargos_autorizados.split(","))
    poderes = [(aprovador.id_associado, None)] if aprovador.cargos & cargos_autorizados else []
    poderes += [(id_delegante, id_delegacao) for id_delegacao, id_delegante, cargos in aprovador.delegacoes if cargos & cargos_autorizados]
    if not poderes:
        return Decisao(False, f"Aprovador não tem o cargo exigido para esta alçada ({_nomes_dos_cargos(db, cargos_autorizados, opcoes_de_cargo)}).")
    # quem delega passa o poder que tem, e quem pediu não tem o de aprovar esta compra
    poderes = [p for p in poderes if p[0] != assinaturas.id_associado_de_quem_pediu]
    if not poderes:
        return Decisao(False, "Quem lhe delegou a aprovação foi quem pediu esta compra, e quem pede não aprova, nem por delegação.")
    # nem o poder de quem tem conflito de interesse com o fornecedor
    poderes = [p for p in poderes if not aprovador.ha_conflito(p[0], solicitacao.id_fornecedor)]
    if not poderes:
        return Decisao(
            False, "Quem lhe delegou a aprovação declarou conflito de interesse com este fornecedor, e o conflito vale também para quem recebeu a "
            "delegação - use outro aprovador.",
        )

    ja_assinou = any(a.id_usuario_aprovador == aprovador.id_usuario for a in assinaturas.dadas)
    livres = [p for p in poderes if p[0] not in assinaturas.titulares]
    if livres and not ja_assinou:
        return Decisao(True, assina=True, id_delegacao=livres[0][1])
    # a faixa mudou depois das assinaturas e o que ela pede agora já está cumprido: a pessoa conclui, sem assinar de novo
    if len(assinaturas.titulares) >= _exigidas(alcada):
        return Decisao(True)
    if ja_assinou:
        return Decisao(False, _JA_ASSINOU)
    return Decisao(
        False, "As duas assinaturas precisam vir de pessoas diferentes: quem delega a aprovação e quem a recebe contam como uma só, e esta compra já tem essa.",
    )


def quem_tem_cada_cargo(db: Session) -> dict[str, set[int]]:
    """Os associados em exercício agora, por cargo."""
    agora = datetime.utcnow()
    quem: dict[str, set[int]] = {}
    for m in db.query(Mandato).filter(Mandato.data_inicio <= agora, Mandato.data_fim_previsto >= agora):
        if m.vigente(agora):
            quem.setdefault(m.cargo_codigo, set()).add(m.id_associado)
    return quem


def falta_quem_assine(
    alcada: AlcadaAprovacao, id_associado_de_quem_pede: Optional[int], em_exercicio: dict[str, set[int]], titulares: Iterable[int] = (),
) -> bool:
    """v9.6f - só para AVISAR (a regra é a de `_pode_aprovar`): quem pede é uma das pessoas que assinam a faixa e, sem ela, não resta quem conclua, ou as
    que restam (com as que já assinaram) não chegam às assinaturas que a faixa exige. A conta é por pessoa: há cargo com mais de uma."""
    podem_assinar = set().union(*(em_exercicio.get(c, set()) for c in alcada.cargos_autorizados.split(",")))
    if id_associado_de_quem_pede not in podem_assinar:
        return False
    outros = podem_assinar - {id_associado_de_quem_pede}
    return not outros or len(outros | set(titulares)) < _exigidas(alcada)


def _travar_solicitacao(db: Session, id_solicitacao: int) -> SolicitacaoCompra:
    """O pedido com a linha travada até o fim da transação: duas decisões sobre a mesma compra passam uma de cada vez, e a segunda já lê o que a primeira
    gravou (e recebe a recusa de sempre)."""
    solicitacao = (
        db.query(SolicitacaoCompra).filter(SolicitacaoCompra.id_solicitacao == id_solicitacao).with_for_update().populate_existing().first()
    )
    if not solicitacao:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")
    return solicitacao


def criar_solicitacao(
    db: Session, *, descricao: str, justificativa: Optional[str], id_fornecedor: Optional[int],
    valor_estimado: Decimal, id_conta_contabil: int, id_centro_custo: Optional[int], id_usuario: int,
) -> SolicitacaoCompra:
    if valor_estimado <= 0:
        raise HTTPException(status_code=400, detail="Valor estimado deve ser maior que zero.")
    solicitacao = SolicitacaoCompra(
        descricao=descricao, justificativa=justificativa, id_fornecedor=id_fornecedor,
        valor_estimado=valor_estimado, id_conta_contabil=id_conta_contabil, id_centro_custo=id_centro_custo,
        id_usuario_solicitante=id_usuario, status="Aguardando Aprovação",
    )
    db.add(solicitacao)
    db.commit()
    db.refresh(solicitacao)
    return solicitacao


def registrar_cotacao(db: Session, *, id_solicitacao: int, id_fornecedor: int, valor: Decimal, anexo: Optional[str], id_usuario: int) -> CotacaoCompra:
    solicitacao = _travar_solicitacao(db, id_solicitacao)
    if solicitacao.status not in ("Aguardando Aprovação",):
        raise HTTPException(status_code=400, detail=f"Solicitação '{solicitacao.status}' não aceita novas cotações.")
    cotacao = CotacaoCompra(id_solicitacao=id_solicitacao, id_fornecedor=id_fornecedor, valor=valor, anexo=anexo, id_usuario_registro=id_usuario)
    db.add(cotacao)
    db.commit()
    db.refresh(cotacao)
    return cotacao


def aprovar_solicitacao(db: Session, *, id_solicitacao: int, id_usuario_aprovador: int) -> dict:
    solicitacao = _travar_solicitacao(db, id_solicitacao)
    if solicitacao.status != "Aguardando Aprovação":
        raise HTTPException(status_code=400, detail=f"Solicitação '{solicitacao.status}' não pode ser aprovada.")

    if solicitacao.valor_estimado >= _valor_minimo_cotacao(db):
        # comparar preços é comparar FORNECEDORES: duas cotações do mesmo fornecedor valem uma
        quantidade_cotacoes = db.query(func.count(distinct(CotacaoCompra.id_fornecedor))).filter(CotacaoCompra.id_solicitacao == id_solicitacao).scalar() or 0
        if quantidade_cotacoes < _QUANTIDADE_MINIMA_COTACOES:
            raise HTTPException(status_code=400, detail=f"Valor acima de {reais(_valor_minimo_cotacao(db))} exige ao menos {_QUANTIDADE_MINIMA_COTACOES} cotações antes de aprovar (tem {quantidade_cotacoes}). As cotações precisam ser de fornecedores diferentes.")

    alcada = alcada_aplicavel(db, solicitacao.valor_estimado)
    aprovador = ler_aprovador(db, id_usuario_aprovador)
    assinaturas = _ler_assinaturas(db, [solicitacao])[id_solicitacao]
    decisao = _pode_aprovar(db, aprovador=aprovador, solicitacao=solicitacao, alcada=alcada, assinaturas=assinaturas)
    if not decisao.pode:
        raise HTTPException(status_code=400 if decisao.motivo == _JA_ASSINOU else 403, detail=decisao.motivo)

    # v3.4 - doação com destinação específica não pode ser gasta em outra finalidade: um centro
    # de custo "restrito" (ver CentroDeCusto.saldo_restrito) só libera a aprovação se o saldo
    # (doações - remanejamentos de saída - gastos já aprovados) cobrir o valor. Checado ANTES de
    # registrar a aprovação - se recusar aqui, ninguém fica com uma aprovação "gasta" sem
    # conseguir completar a solicitação depois que o remanejamento acontecer. Import local pra
    # evitar dependência circular entre os módulos de serviço.
    if solicitacao.id_centro_custo:
        # travado até o fim da transação, e sempre DEPOIS do pedido: duas compras do mesmo centro passam uma de cada vez, e a segunda já lê o saldo
        # sem o valor da primeira
        centro_custo = (
            db.query(CentroDeCusto).filter(CentroDeCusto.id_centro_custo == solicitacao.id_centro_custo).with_for_update().populate_existing().first()
        )
        if centro_custo and centro_custo.saldo_restrito:
            from app.services.doacoes import saldo_disponivel_centro_custo

            saldo = saldo_disponivel_centro_custo(db, solicitacao.id_centro_custo)
            if solicitacao.valor_estimado > saldo:
                raise HTTPException(status_code=400, detail=f"Centro de custo '{centro_custo.nome}' tem destinação restrita e saldo insuficiente (disponível: {reais(saldo)}) - registre um remanejamento formal antes de aprovar.")

    quantidade_aprovacoes = len(assinaturas.titulares)
    if decisao.assina:
        db.add(AprovacaoCompra(
            id_solicitacao=id_solicitacao, id_usuario_aprovador=id_usuario_aprovador, id_associado_creditado=aprovador.id_associado,
            id_delegacao_usada=decisao.id_delegacao,
        ))
        quantidade_aprovacoes += 1

    # a assinatura e o que ela fecha (a situação e o título a pagar) são gravados juntos, com o pedido travado
    quantidade_exigida = _exigidas(alcada)
    if quantidade_aprovacoes < quantidade_exigida:
        db.commit()
        return {"mensagem": f"Aprovação registrada ({quantidade_aprovacoes}/{quantidade_exigida}) - aguardando mais aprovações.", "status": solicitacao.status, "aprovacoes": quantidade_aprovacoes, "aprovacoes_exigidas": quantidade_exigida}

    solicitacao.status = "Aprovada"
    titulo = TituloFinanceiro(
        tipo_titulo="A Pagar", id_conta_contabil=solicitacao.id_conta_contabil, id_fornecedor=solicitacao.id_fornecedor,
        descricao=f"Compra aprovada #{solicitacao.id_solicitacao} — {solicitacao.descricao}",
        valor_original=solicitacao.valor_estimado, saldo_devedor=solicitacao.valor_estimado,
        data_vencimento=datetime.utcnow(), status="Pendente",
    )
    db.add(titulo)
    db.flush()
    solicitacao.id_titulo_gerado = titulo.id_titulo
    db.commit()
    return {"mensagem": "Solicitação aprovada - título gerado.", "status": solicitacao.status, "id_titulo_gerado": titulo.id_titulo}


def reprovar_solicitacao(db: Session, *, id_solicitacao: int, motivo: str) -> SolicitacaoCompra:
    solicitacao = _travar_solicitacao(db, id_solicitacao)
    if solicitacao.status != "Aguardando Aprovação":
        raise HTTPException(status_code=400, detail=f"Solicitação '{solicitacao.status}' não pode ser reprovada.")
    solicitacao.status = "Reprovada"
    solicitacao.motivo_reprovacao = motivo
    db.commit()
    db.refresh(solicitacao)
    return solicitacao


def solicitacoes_que_aguardam_a_assinatura(db: Session, id_usuario: int) -> list[dict]:
    """v9.6b - as compras que esperam a assinatura DESTA pessoa (a Visão geral do Financeiro e o número de Compras no menu): aguardando aprovação,
    a pessoa pode aprovar pela alçada do valor (cargo, delegação, quem pediu não aprova e conflito de interesse: a mesma regra de
    `aprovar_solicitacao`) e ainda não assinou, ou falta só concluir. Valor sem alçada fica de fora (ninguém aprova). Só lê: aprovar continua sendo
    `aprovar_solicitacao`, que revalida tudo na hora."""
    pendentes = (
        db.query(SolicitacaoCompra)
        .filter(SolicitacaoCompra.status == "Aguardando Aprovação")
        .order_by(SolicitacaoCompra.data_solicitacao, SolicitacaoCompra.id_solicitacao)
        .all()
    )
    if not pendentes:
        return []
    ids = [s.id_solicitacao for s in pendentes]
    assinaturas = _ler_assinaturas(db, pendentes)
    cotacoes = dict(
        db.query(CotacaoCompra.id_solicitacao, func.count(distinct(CotacaoCompra.id_fornecedor)))
        .filter(CotacaoCompra.id_solicitacao.in_(ids)).group_by(CotacaoCompra.id_solicitacao).all()
    )
    minimo_para_cotar = _valor_minimo_cotacao(db)
    # v9.6w: a pessoa, as faixas e os nomes dos cargos lidos uma vez só (a regra continua a de `_pode_aprovar` e `alcada_aplicavel`)
    aprovador = ler_aprovador(db, id_usuario)
    ativas = _alcadas_ativas(db)
    opcoes = _opcoes_de_cargo(db)

    resultado = []
    for solicitacao in pendentes:
        ja_assinaram = assinaturas[solicitacao.id_solicitacao]
        alcada = _alcada_entre(ativas, solicitacao.valor_estimado)
        if alcada is None:
            continue
        if not _pode_aprovar(
            db, aprovador=aprovador, solicitacao=solicitacao, alcada=alcada, assinaturas=ja_assinaram, opcoes_de_cargo=opcoes,
        ).pode:
            continue
        tem_cotacoes = cotacoes.get(solicitacao.id_solicitacao, 0)
        faltam_cotacoes = (
            max(0, _QUANTIDADE_MINIMA_COTACOES - tem_cotacoes) if solicitacao.valor_estimado >= minimo_para_cotar else 0
        )
        resultado.append({
            "solicitacao": solicitacao,
            "alcada": alcada,
            "cargos": _nomes_dos_cargos(db, set(alcada.cargos_autorizados.split(",")), opcoes),
            "exigidas": _exigidas(alcada),
            "assinaturas": ja_assinaram.dadas,
            "id_associado_de_quem_pediu": ja_assinaram.id_associado_de_quem_pediu,
            "faltam_cotacoes": faltam_cotacoes,
        })
    return resultado


_JA_DECIDIDAS = ("Aprovada", "Paga", "Reprovada")
_MES = re.compile(r"(2[01]\d{2})-(0[1-9]|1[0-2])", re.ASCII)


def _limites_do_mes(db: Session, mes: str) -> tuple[datetime, datetime]:
    """O começo do mês e o do mês seguinte no relógio da associação, em UTC sem fuso (como `data_solicitacao` é gravada): o pedido feito às 22h30 do
    dia 31 em Belém é daquele mês, e não do seguinte."""
    achado = _MES.fullmatch(mes)
    if not achado:
        raise HTTPException(status_code=400, detail="Mês inválido - use o formato AAAA-MM.")
    primeiro = date(int(achado.group(1)), int(achado.group(2)), 1)
    seguinte = (primeiro + timedelta(days=32)).replace(day=1)
    fuso = fuso_da_associacao(db)
    inicio, fim = (
        datetime(d.year, d.month, 1, tzinfo=fuso).astimezone(timezone.utc).replace(tzinfo=None) for d in (primeiro, seguinte)
    )
    return inicio, fim


SEM_NOME_CADASTRADO = "Usuário sem nome cadastrado"


def nomes_dos_usuarios(db: Session, ids: set[int]) -> dict[int, str]:
    """O nome do associado; a conta de acesso sem associado não tem nome, e a tela diz isso (nunca o e-mail)."""
    if not ids:
        return {}
    nomes = dict.fromkeys(ids, SEM_NOME_CADASTRADO)
    nomes.update({
        id_usuario: nome for id_usuario, nome in db.query(Associado.id_usuario, Pessoa.nome_completo)
        .join(Pessoa, Pessoa.id_pessoa == Associado.id_pessoa).filter(Associado.id_usuario.in_(ids)) if nome
    })
    return nomes


def _etapa(solicitacao: SolicitacaoCompra, titulo: Optional[TituloFinanceiro]) -> str:
    """"Paga" é lida do título gerado, nunca gravada no pedido: estornada a baixa, o título volta a pendente e o pedido volta a "aprovada" sozinho."""
    if solicitacao.status == "Reprovada":
        return "reprovada"
    if solicitacao.status in ("Aprovada", "Paga"):
        return "paga" if titulo is not None and titulo.status == "Pago" else "aprovada"
    return "esperando"


def _montar_pedidos(db: Session, solicitacoes: list[SolicitacaoCompra], id_usuario: int) -> list[dict]:
    """Cada pedido com tudo o que o cartão mostra, lido em lote (nenhuma consulta por pedido). `posso_aprovar` passa por `_pode_aprovar`, a mesma regra
    de `aprovar_solicitacao`, que revalida na hora."""
    if not solicitacoes:
        return []
    ids = [s.id_solicitacao for s in solicitacoes]
    assinaturas = _ler_assinaturas(db, solicitacoes)
    cotacoes: dict[int, list[CotacaoCompra]] = {}
    for c in db.query(CotacaoCompra).filter(CotacaoCompra.id_solicitacao.in_(ids)).order_by(CotacaoCompra.valor, CotacaoCompra.id_cotacao):
        cotacoes.setdefault(c.id_solicitacao, []).append(c)

    ids_titulos = {s.id_titulo_gerado for s in solicitacoes if s.id_titulo_gerado}
    titulos, pago_em = {}, {}
    if ids_titulos:
        titulos = {t.id_titulo: t for t in db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo.in_(ids_titulos)).all()}
        pago_em = dict(
            db.query(LancamentoContabil.id_titulo, func.max(LancamentoContabil.data_lancamento))
            .filter(
                LancamentoContabil.id_titulo.in_(ids_titulos), LancamentoContabil.tipo_origem == "BAIXA_TITULO", LancamentoContabil.estornado.is_(False),
            )
            .group_by(LancamentoContabil.id_titulo).all()
        )
    ids_fornecedores = {s.id_fornecedor for s in solicitacoes if s.id_fornecedor} | {c.id_fornecedor for lista in cotacoes.values() for c in lista}
    fornecedores = dict(
        db.query(Fornecedor.id_fornecedor, Fornecedor.razao_social).filter(Fornecedor.id_fornecedor.in_(ids_fornecedores)).all()
    ) if ids_fornecedores else {}
    nomes = nomes_dos_usuarios(
        db, {s.id_usuario_solicitante for s in solicitacoes if s.id_usuario_solicitante} | {a.id_usuario_aprovador for l in assinaturas.values() for a in l.dadas},
    )
    minimo_para_cotar = _valor_minimo_cotacao(db)
    aprovador, ativas, opcoes, em_exercicio = ler_aprovador(db, id_usuario), _alcadas_ativas(db), _opcoes_de_cargo(db), quem_tem_cada_cargo(db)
    cargo = leitor_de_cargos(
        db, [i for l in assinaturas.values() for i in (l.id_associado_de_quem_pediu, *(a.id_associado_creditado for a in l.dadas))], opcoes,
    )

    pedidos = []
    for s in solicitacoes:
        titulo = titulos.get(s.id_titulo_gerado)
        etapa = _etapa(s, titulo)
        do_pedido = assinaturas[s.id_solicitacao]
        ja_assinaram = do_pedido.dadas
        as_cotacoes = cotacoes.get(s.id_solicitacao, [])
        alcada, exigidas, posso, faltam, sem_quem_assine = None, None, False, 0, False
        if etapa == "esperando":
            alcada = _alcada_entre(ativas, s.valor_estimado)
            if s.valor_estimado >= minimo_para_cotar:
                faltam = max(0, _QUANTIDADE_MINIMA_COTACOES - len({c.id_fornecedor for c in as_cotacoes}))
            if alcada is not None:
                exigidas = _exigidas(alcada)
                posso = s.status == "Aguardando Aprovação" and _pode_aprovar(
                    db, aprovador=aprovador, solicitacao=s, alcada=alcada, assinaturas=do_pedido, opcoes_de_cargo=opcoes,
                ).pode
                sem_quem_assine = falta_quem_assine(alcada, do_pedido.id_associado_de_quem_pediu, em_exercicio, do_pedido.titulares)
        elif etapa != "reprovada":
            exigidas = len(ja_assinaram)  # já decidida: valem as assinaturas que teve, mesmo que a faixa tenha mudado depois
        pedidos.append({
            "id_solicitacao": s.id_solicitacao, "descricao": s.descricao, "justificativa": s.justificativa,
            "id_fornecedor": s.id_fornecedor, "valor_estimado": s.valor_estimado, "id_conta_contabil": s.id_conta_contabil,
            "id_centro_custo": s.id_centro_custo, "status": s.status, "id_usuario_solicitante": s.id_usuario_solicitante,
            "motivo_reprovacao": s.motivo_reprovacao, "id_titulo_gerado": s.id_titulo_gerado, "data_solicitacao": s.data_solicitacao,
            "nome_solicitante": nomes.get(s.id_usuario_solicitante),
            "cargo_solicitante": cargo(do_pedido.id_associado_de_quem_pediu, s.data_solicitacao), "fornecedor": fornecedores.get(s.id_fornecedor), "etapa": etapa,
            "aprovacoes": [
                {
                    "nome": nomes.get(a.id_usuario_aprovador), "cargo": cargo(a.id_associado_creditado, a.data_aprovacao), "data": a.data_aprovacao,
                    "por_delegacao": a.id_delegacao_usada is not None,
                }
                for a in ja_assinaram
            ],
            "exigidas": exigidas,
            "alcada": {
                "valor_minimo": alcada.valor_minimo, "valor_maximo": alcada.valor_maximo, "exige_dupla_assinatura": alcada.exige_dupla_assinatura,
                "cargos": _lista_dos_cargos(db, set(alcada.cargos_autorizados.split(",")), opcoes),
            } if alcada is not None else None,
            "posso_aprovar": posso, "falta_quem_assine": sem_quem_assine, "faltam_cotacoes": faltam,
            "cotacoes": [{"id_cotacao": c.id_cotacao, "fornecedor": fornecedores.get(c.id_fornecedor), "valor": c.valor} for c in as_cotacoes],
            "titulo": {
                "id_titulo": titulo.id_titulo, "situacao": titulo.status, "vencimento": titulo.data_vencimento,
                "pago_em": pago_em.get(titulo.id_titulo) if etapa == "paga" else None,
            } if titulo is not None else None,
        })
    return pedidos


def quadro_de_compras(
    db: Session, *, id_usuario: int, status: Optional[str] = None, mes: Optional[str] = None, id_usuario_solicitante: Optional[int] = None,
    valor_min: Optional[Decimal] = None, valor_max: Optional[Decimal] = None, so_minha_assinatura: bool = False, busca: Optional[str] = None,
) -> list[dict] | dict:
    """v9.6f - os pedidos de compra. Sem `mes`, a lista de sempre. Com `mes`, o quadro: os pedidos do mês, à parte os de meses ANTERIORES que ainda
    esperam assinatura (a faixa amarela: não se esquece nenhum), quem pediu neles (para o filtro) e os meses que têm pedido (as "Arquivadas")."""
    consulta = db.query(SolicitacaoCompra)
    if status:
        consulta = consulta.filter(SolicitacaoCompra.status == status)
    sem_filtros = consulta
    if id_usuario_solicitante is not None:
        consulta = consulta.filter(SolicitacaoCompra.id_usuario_solicitante == id_usuario_solicitante)
    if so_minha_assinatura:  # o que já foi decidido e o que a pessoa pediu nunca espera por ela: nem se lê (o resto da regra é de `_pode_aprovar`)
        consulta = consulta.filter(
            SolicitacaoCompra.status == "Aguardando Aprovação", SolicitacaoCompra.id_usuario_solicitante.is_distinct_from(id_usuario),
        )
    if valor_min is not None:
        consulta = consulta.filter(SolicitacaoCompra.valor_estimado >= valor_min)
    if valor_max is not None:
        consulta = consulta.filter(SolicitacaoCompra.valor_estimado <= valor_max)
    if busca and busca.strip():
        termo = busca.strip()
        consulta = consulta.filter(or_(
            SolicitacaoCompra.descricao.icontains(termo, autoescape=True),
            SolicitacaoCompra.id_usuario_solicitante.in_(
                db.query(Associado.id_usuario).join(Pessoa, Associado.id_pessoa == Pessoa.id_pessoa)
                .filter(Associado.id_usuario.isnot(None), Pessoa.nome_completo.icontains(termo, autoescape=True))
            ),
            SolicitacaoCompra.id_fornecedor.in_(db.query(Fornecedor.id_fornecedor).filter(Fornecedor.razao_social.icontains(termo, autoescape=True))),
        ))

    def montar(solicitacoes) -> list[dict]:
        pedidos = _montar_pedidos(db, solicitacoes, id_usuario)
        return [p for p in pedidos if p["posso_aprovar"]] if so_minha_assinatura else pedidos

    # v9.3b: a mais nova primeiro, com desempate pelo número (várias no mesmo dia)
    da_mais_nova = (SolicitacaoCompra.data_solicitacao.desc(), SolicitacaoCompra.id_solicitacao.desc())
    if mes is None:
        return montar(consulta.order_by(*da_mais_nova).all())

    inicio, fim = _limites_do_mes(db, mes)
    no_mes = (SolicitacaoCompra.data_solicitacao >= inicio, SolicitacaoCompra.data_solicitacao < fim)
    esquecidas = (SolicitacaoCompra.data_solicitacao < inicio, SolicitacaoCompra.status.notin_(_JA_DECIDIDAS))
    ids_de_quem_pediu = {
        i for (i,) in sem_filtros.with_entities(SolicitacaoCompra.id_usuario_solicitante).filter(or_(and_(*no_mes), and_(*esquecidas))).distinct() if i
    }
    fuso = fuso_da_associacao(db)
    por_mes = Counter(
        instante_local(quando, fuso).strftime("%Y-%m") for (quando,) in db.query(SolicitacaoCompra.data_solicitacao) if quando
    )
    return {
        "mes": mes,
        "itens": montar(consulta.filter(*no_mes).order_by(*da_mais_nova).all()),
        "de_outros_meses": montar(consulta.filter(*esquecidas).order_by(SolicitacaoCompra.data_solicitacao, SolicitacaoCompra.id_solicitacao).all()),
        "solicitantes": sorted(
            ({"id_usuario": i, "nome": n} for i, n in nomes_dos_usuarios(db, ids_de_quem_pediu).items()), key=lambda x: x["nome"].casefold(),
        ),
        "meses": [{"mes": m, "total": n} for m, n in sorted(por_mes.items(), reverse=True)],
    }
