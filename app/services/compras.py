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
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, distinct, func, or_
from sqlalchemy.orm import Session

from app.config_cache import obter_configuracao
from app.models.associados import Associado
from app.models.compras import AlcadaAprovacao, AprovacaoCompra, CotacaoCompra, DelegacaoAprovacao, SolicitacaoCompra
from app.models.core import Catalogo, OpcaoCatalogo, Usuario
from app.models.financeiro import CentroDeCusto, Fornecedor, LancamentoContabil, TituloFinanceiro
from app.models.mandatos import DeclaracaoConflitoInteresse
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
    sobrepõem, vale a que começa mais alto; a régua da tela de Alçadas mostra a sobreposição)."""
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
    cargos de quem delegou, e as declarações de conflito de interesse ativas. A regra em si continua uma só, em `_pode_aprovar`."""
    id_usuario: int
    id_associado: Optional[int] = None
    cargos: set[str] = field(default_factory=set)
    delegacoes: list[tuple[int, set[str]]] = field(default_factory=list)
    conflitos: list[Optional[int]] = field(default_factory=list)  # o fornecedor de cada declaração ativa (None = qualquer fornecedor)

    def tem_conflito(self, id_fornecedor: Optional[int]) -> bool:
        return any(c is None or c == id_fornecedor for c in self.conflitos)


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
        .order_by(DelegacaoAprovacao.id_delegacao)
        .all()
    )
    conflitos = [
        d.id_fornecedor for d in db.query(DeclaracaoConflitoInteresse).filter(
            DeclaracaoConflitoInteresse.id_associado == associado.id_associado, DeclaracaoConflitoInteresse.ativa.is_(True),
        ).all()
    ]
    return Aprovador(
        id_usuario=id_usuario, id_associado=associado.id_associado, cargos=_cargos_vigentes(db, associado.id_associado),
        delegacoes=[(d.id_delegacao, _cargos_vigentes(db, d.id_associado_delegante)) for d in delegacoes], conflitos=conflitos,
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


def _pode_aprovar(
    db: Session, *, id_usuario_aprovador: int, solicitacao: SolicitacaoCompra, alcada: AlcadaAprovacao, aprovador: Optional[Aprovador] = None,
    opcoes_de_cargo: Optional[list[tuple[str, Optional[str]]]] = None,
) -> tuple[bool, Optional[str], Optional[int]]:
    """Retorna (pode, motivo_recusa, id_delegacao_usada). `aprovador` (v9.6f): o que já foi lido da pessoa (`ler_aprovador`), para a lista do quadro não
    reler tudo a cada pedido; sem ele, lê agora. A regra é esta, e só esta: aprovar, a Visão geral e o "posso aprovar" da lista passam por aqui."""
    if id_usuario_aprovador == solicitacao.id_usuario_solicitante:
        return False, "Quem solicitou a compra não pode aprová-la (segregação de funções).", None

    quem = aprovador if aprovador is not None and aprovador.id_usuario == id_usuario_aprovador else ler_aprovador(db, id_usuario_aprovador)
    if quem.id_associado is None:
        return False, "Aprovador não está vinculado a um associado com mandato.", None

    if quem.tem_conflito(solicitacao.id_fornecedor):
        return False, "Aprovador tem declaração de conflito de interesse ativa envolvendo este fornecedor - use outro aprovador.", None

    cargos_autorizados = set(alcada.cargos_autorizados.split(","))
    if quem.cargos & cargos_autorizados:
        return True, None, None

    # v3.3 - delegação temporária: alguém com o cargo exigido pode delegar a aprovação a outra
    # pessoa (ex.: tesoureiro de férias delega ao vice) - sempre rastreável, quem de fato aprovou
    # continua sendo `id_usuario_aprovador`. Só vale dentro do período da delegação (ver `ler_aprovador`).
    for id_delegacao, cargos_do_delegante in quem.delegacoes:
        if cargos_do_delegante & cargos_autorizados:
            return True, None, id_delegacao

    return False, f"Aprovador não tem o cargo exigido para esta alçada ({_nomes_dos_cargos(db, cargos_autorizados, opcoes_de_cargo)}).", None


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
    solicitacao = db.query(SolicitacaoCompra).filter(SolicitacaoCompra.id_solicitacao == id_solicitacao).first()
    if not solicitacao:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")
    if solicitacao.status not in ("Aguardando Aprovação",):
        raise HTTPException(status_code=400, detail=f"Solicitação '{solicitacao.status}' não aceita novas cotações.")
    cotacao = CotacaoCompra(id_solicitacao=id_solicitacao, id_fornecedor=id_fornecedor, valor=valor, anexo=anexo, id_usuario_registro=id_usuario)
    db.add(cotacao)
    db.commit()
    db.refresh(cotacao)
    return cotacao


def aprovar_solicitacao(db: Session, *, id_solicitacao: int, id_usuario_aprovador: int) -> dict:
    solicitacao = db.query(SolicitacaoCompra).filter(SolicitacaoCompra.id_solicitacao == id_solicitacao).first()
    if not solicitacao:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")
    if solicitacao.status != "Aguardando Aprovação":
        raise HTTPException(status_code=400, detail=f"Solicitação '{solicitacao.status}' não pode ser aprovada.")

    if solicitacao.valor_estimado >= _valor_minimo_cotacao(db):
        # comparar preços é comparar FORNECEDORES: duas cotações do mesmo fornecedor valem uma
        quantidade_cotacoes = db.query(func.count(distinct(CotacaoCompra.id_fornecedor))).filter(CotacaoCompra.id_solicitacao == id_solicitacao).scalar() or 0
        if quantidade_cotacoes < _QUANTIDADE_MINIMA_COTACOES:
            raise HTTPException(status_code=400, detail=f"Valor acima de {reais(_valor_minimo_cotacao(db))} exige ao menos {_QUANTIDADE_MINIMA_COTACOES} cotações antes de aprovar (tem {quantidade_cotacoes}). As cotações precisam ser de fornecedores diferentes.")

    alcada = alcada_aplicavel(db, solicitacao.valor_estimado)
    pode, motivo, id_delegacao = _pode_aprovar(db, id_usuario_aprovador=id_usuario_aprovador, solicitacao=solicitacao, alcada=alcada)
    if not pode:
        raise HTTPException(status_code=403, detail=motivo)

    ja_aprovou = db.query(AprovacaoCompra).filter(
        AprovacaoCompra.id_solicitacao == id_solicitacao, AprovacaoCompra.id_usuario_aprovador == id_usuario_aprovador,
    ).first()
    if ja_aprovou:
        raise HTTPException(status_code=400, detail="Este usuário já aprovou esta solicitação.")

    # v3.4 - doação com destinação específica não pode ser gasta em outra finalidade: um centro
    # de custo "restrito" (ver CentroDeCusto.saldo_restrito) só libera a aprovação se o saldo
    # (doações - remanejamentos de saída - gastos já aprovados) cobrir o valor. Checado ANTES de
    # registrar a aprovação - se recusar aqui, ninguém fica com uma aprovação "gasta" sem
    # conseguir completar a solicitação depois que o remanejamento acontecer. Import local pra
    # evitar dependência circular entre os módulos de serviço.
    if solicitacao.id_centro_custo:
        centro_custo = db.query(CentroDeCusto).filter(CentroDeCusto.id_centro_custo == solicitacao.id_centro_custo).first()
        if centro_custo and centro_custo.saldo_restrito:
            from app.services.doacoes import saldo_disponivel_centro_custo

            saldo = saldo_disponivel_centro_custo(db, solicitacao.id_centro_custo)
            if solicitacao.valor_estimado > saldo:
                raise HTTPException(status_code=400, detail=f"Centro de custo '{centro_custo.nome}' tem destinação restrita e saldo insuficiente (disponível: {reais(saldo)}) - registre um remanejamento formal antes de aprovar.")

    associado = _associado_do_usuario(db, id_usuario_aprovador)
    db.add(AprovacaoCompra(
        id_solicitacao=id_solicitacao, id_usuario_aprovador=id_usuario_aprovador,
        id_associado_creditado=associado.id_associado if associado else None, id_delegacao_usada=id_delegacao,
    ))
    db.commit()

    quantidade_aprovacoes = db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao == id_solicitacao).count()
    quantidade_exigida = 2 if alcada.exige_dupla_assinatura else 1
    if quantidade_aprovacoes < quantidade_exigida:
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
    solicitacao = db.query(SolicitacaoCompra).filter(SolicitacaoCompra.id_solicitacao == id_solicitacao).first()
    if not solicitacao:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")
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
    `aprovar_solicitacao`) e ainda não assinou. Valor sem alçada fica de fora (ninguém aprova). Só lê: aprovar continua sendo `aprovar_solicitacao`,
    que revalida tudo na hora."""
    pendentes = (
        db.query(SolicitacaoCompra)
        .filter(SolicitacaoCompra.status == "Aguardando Aprovação")
        .order_by(SolicitacaoCompra.data_solicitacao, SolicitacaoCompra.id_solicitacao)
        .all()
    )
    if not pendentes:
        return []
    ids = [s.id_solicitacao for s in pendentes]
    assinaturas: dict[int, list[AprovacaoCompra]] = {}
    for aprovacao in (
        db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao.in_(ids))
        .order_by(AprovacaoCompra.data_aprovacao, AprovacaoCompra.id_aprovacao).all()
    ):
        assinaturas.setdefault(aprovacao.id_solicitacao, []).append(aprovacao)
    cotacoes = dict(
        db.query(CotacaoCompra.id_solicitacao, func.count(distinct(CotacaoCompra.id_fornecedor)))
        .filter(CotacaoCompra.id_solicitacao.in_(ids)).group_by(CotacaoCompra.id_solicitacao).all()
    )
    minimo_para_cotar = _valor_minimo_cotacao(db)
    # v9.6f: a pessoa e as faixas lidas uma vez só (a regra continua a de `_pode_aprovar` e `alcada_aplicavel`)
    aprovador = ler_aprovador(db, id_usuario)
    ativas = _alcadas_ativas(db)

    resultado = []
    for solicitacao in pendentes:
        ja_assinaram = assinaturas.get(solicitacao.id_solicitacao, [])
        if any(a.id_usuario_aprovador == id_usuario for a in ja_assinaram):
            continue
        alcada = _alcada_entre(ativas, solicitacao.valor_estimado)
        if alcada is None:
            continue
        pode, _motivo, _delegacao = _pode_aprovar(db, id_usuario_aprovador=id_usuario, solicitacao=solicitacao, alcada=alcada, aprovador=aprovador)
        if not pode:
            continue
        tem_cotacoes = cotacoes.get(solicitacao.id_solicitacao, 0)
        faltam_cotacoes = (
            max(0, _QUANTIDADE_MINIMA_COTACOES - tem_cotacoes) if solicitacao.valor_estimado >= minimo_para_cotar else 0
        )
        resultado.append({
            "solicitacao": solicitacao,
            "alcada": alcada,
            "cargos": _nomes_dos_cargos(db, set(alcada.cargos_autorizados.split(","))),
            "exigidas": 2 if alcada.exige_dupla_assinatura else 1,
            "assinaturas": ja_assinaram,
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


def _nomes_dos_usuarios(db: Session, ids: set[int]) -> dict[int, str]:
    """O nome do associado e, sem associado, o e-mail de acesso (a mesma regra da trilha de aprovações)."""
    if not ids:
        return {}
    nomes = {u.id_usuario: u.email for u in db.query(Usuario).filter(Usuario.id_usuario.in_(ids)).all()}
    nomes.update({a.id_usuario: a.nome_completo for a in db.query(Associado).filter(Associado.id_usuario.in_(ids)).all() if a.nome_completo})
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
    assinaturas: dict[int, list[AprovacaoCompra]] = {}
    for a in (
        db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao.in_(ids)).order_by(AprovacaoCompra.data_aprovacao, AprovacaoCompra.id_aprovacao)
    ):
        assinaturas.setdefault(a.id_solicitacao, []).append(a)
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
    nomes = _nomes_dos_usuarios(
        db, {s.id_usuario_solicitante for s in solicitacoes if s.id_usuario_solicitante} | {a.id_usuario_aprovador for l in assinaturas.values() for a in l},
    )
    minimo_para_cotar = _valor_minimo_cotacao(db)
    aprovador, ativas, opcoes = ler_aprovador(db, id_usuario), _alcadas_ativas(db), _opcoes_de_cargo(db)

    pedidos = []
    for s in solicitacoes:
        titulo = titulos.get(s.id_titulo_gerado)
        etapa = _etapa(s, titulo)
        ja_assinaram = assinaturas.get(s.id_solicitacao, [])
        as_cotacoes = cotacoes.get(s.id_solicitacao, [])
        alcada, exigidas, posso, faltam = None, None, False, 0
        if etapa == "esperando":
            alcada = _alcada_entre(ativas, s.valor_estimado)
            if s.valor_estimado >= minimo_para_cotar:
                faltam = max(0, _QUANTIDADE_MINIMA_COTACOES - len({c.id_fornecedor for c in as_cotacoes}))
            if alcada is not None:
                exigidas = 2 if alcada.exige_dupla_assinatura else 1
                if s.status == "Aguardando Aprovação" and all(a.id_usuario_aprovador != id_usuario for a in ja_assinaram):
                    posso, _motivo, _delegacao = _pode_aprovar(
                        db, id_usuario_aprovador=id_usuario, solicitacao=s, alcada=alcada, aprovador=aprovador, opcoes_de_cargo=opcoes,
                    )
        elif etapa != "reprovada":
            exigidas = len(ja_assinaram)  # já decidida: valem as assinaturas que teve, mesmo que a faixa tenha mudado depois
        pedidos.append({
            "id_solicitacao": s.id_solicitacao, "descricao": s.descricao, "justificativa": s.justificativa,
            "id_fornecedor": s.id_fornecedor, "valor_estimado": s.valor_estimado, "id_conta_contabil": s.id_conta_contabil,
            "id_centro_custo": s.id_centro_custo, "status": s.status, "id_usuario_solicitante": s.id_usuario_solicitante,
            "motivo_reprovacao": s.motivo_reprovacao, "id_titulo_gerado": s.id_titulo_gerado, "data_solicitacao": s.data_solicitacao,
            "nome_solicitante": nomes.get(s.id_usuario_solicitante), "fornecedor": fornecedores.get(s.id_fornecedor), "etapa": etapa,
            "aprovacoes": [
                {"nome": nomes.get(a.id_usuario_aprovador), "data": a.data_aprovacao, "por_delegacao": a.id_delegacao_usada is not None} for a in ja_assinaram
            ],
            "exigidas": exigidas,
            "alcada": {
                "valor_minimo": alcada.valor_minimo, "valor_maximo": alcada.valor_maximo, "exige_dupla_assinatura": alcada.exige_dupla_assinatura,
                "cargos": _lista_dos_cargos(db, set(alcada.cargos_autorizados.split(",")), opcoes),
            } if alcada is not None else None,
            "posso_aprovar": posso, "faltam_cotacoes": faltam,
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
            ({"id_usuario": i, "nome": n} for i, n in _nomes_dos_usuarios(db, ids_de_quem_pediu).items()), key=lambda x: x["nome"].casefold(),
        ),
        "meses": [{"mes": m, "total": n} for m, n in sorted(por_mes.items(), reverse=True)],
    }
