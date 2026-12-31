"""v4.9 (FASE 4) - fechamento financeiro automático do evento: snapshot versionado (nunca
editado - gerar de novo cria uma linha nova, mesmo raciocínio de `RelatorioFinalProjeto`, v3.6).
`total_arrecadado`/`total_custos`/`resultado` são a soma das partidas do razão contábil que são
deste evento (`_partidas_do_evento`): o que entrou e o que foi devolvido das inscrições dele, com ou sem
centro de custo na baixa, mais o que foi lançado no centro de custo dele."""
from datetime import datetime
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.eventos import STATUS_EVENTO_ADIADO, STATUS_EVENTO_CANCELADO, Evento, SessaoEvento
from app.models.financeiro import LancamentoContabil, PartidaContabil, PlanoDeContas, TituloFinanceiro
from app.models.financeiro_evento import FechamentoEvento
from app.models.motores import CANCELADO, Inscricao, RegistroPresenca
from app.services import cobranca_evento as servico_cobranca_evento
from app.services import eventos as servico_eventos
from app.services import pesquisa_satisfacao as servico_pesquisa_satisfacao
from app.services.contabilidade import DEBITO

CONTEXTO_EVENTO = "Evento"
CONTEXTO_SESSAO_EVENTO = "SessaoEvento"


def _ids_contexto_do_evento(db: Session, id_evento: int) -> list[tuple[str, int]]:
    contextos = [(CONTEXTO_EVENTO, id_evento)]
    for s in db.query(SessaoEvento).filter(SessaoEvento.id_evento == id_evento).all():
        contextos.append((CONTEXTO_SESSAO_EVENTO, s.id_sessao))
    return contextos


def _titulos_de_inscricao(db: Session, contextos: list[tuple[str, int]]) -> set[int]:
    """As cobranças das inscrições (também das canceladas: o que entrou, entrou) e as devoluções delas. Quem desistiu com devolução e voltou tem uma cobrança nova: a antiga, que
    já não está ligada à inscrição, é achada pelo número escrito na descrição."""
    cobranca_atual = {
        id_inscricao: id_titulo for contexto_tipo, id_contexto in contextos
        for id_inscricao, id_titulo in db.query(Inscricao.id_inscricao, Inscricao.id_titulo_cobranca).filter(
            Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto,
        )
    }
    devolvidos = db.query(TituloFinanceiro.id_titulo, TituloFinanceiro.descricao).filter(TituloFinanceiro.id_titulo.in_(
        db.query(TituloFinanceiro.id_titulo_reembolso_de).filter(TituloFinanceiro.id_titulo_reembolso_de.isnot(None))
    ))
    cobrancas = {i for i in cobranca_atual.values() if i is not None}
    cobrancas |= {i for i, descricao in devolvidos if servico_cobranca_evento.numero_da_inscricao(descricao) in cobranca_atual}
    return cobrancas | {i for (i,) in db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.id_titulo_reembolso_de.in_(cobrancas))}


def _titulos_de_outro_evento(db: Session, ids_titulos: set[int], do_evento: set[int]) -> set[int]:
    """Dos títulos pedidos, os que são de inscrição (cobrança ou devolução) e não são deste evento."""
    outros = ids_titulos - do_evento
    if not outros:
        return set()
    devolucao_de = dict(db.query(TituloFinanceiro.id_titulo, TituloFinanceiro.id_titulo_reembolso_de).filter(TituloFinanceiro.id_titulo.in_(outros)).all())
    cobranca_de = {i: devolucao_de.get(i) or i for i in outros}
    de_inscricao = {i for (i,) in db.query(Inscricao.id_titulo_cobranca).filter(Inscricao.id_titulo_cobranca.in_(set(cobranca_de.values())))}
    descricoes = db.query(TituloFinanceiro.id_titulo, TituloFinanceiro.descricao).filter(TituloFinanceiro.id_titulo.in_(set(cobranca_de.values())))
    de_inscricao |= {i for i, descricao in descricoes if servico_cobranca_evento.numero_da_inscricao(descricao) is not None}
    return {i for i, cobranca in cobranca_de.items() if cobranca in de_inscricao}


def _partidas_do_evento(db: Session, evento: Evento) -> list[tuple]:
    """(tipo da conta, tipo da partida, valor, registrado em) de tudo o que é deste evento no razão, em contas de receita e de despesa, até agora. O centro de custo pode ser o
    mesmo de outra edição: o dinheiro das inscrições da outra não entra aqui."""
    do_evento = _titulos_de_inscricao(db, _ids_contexto_do_evento(db, evento.id_evento))
    linhas = (
        db.query(PartidaContabil.id_centro_custo, LancamentoContabil.id_titulo, PlanoDeContas.tipo, PartidaContabil.tipo_partida, PartidaContabil.valor, LancamentoContabil.registrado_em)
        .join(LancamentoContabil, LancamentoContabil.id_lancamento == PartidaContabil.id_lancamento)
        .join(PlanoDeContas, PlanoDeContas.id_conta == PartidaContabil.id_conta)
        .filter(
            PlanoDeContas.tipo.in_(("Receita", "Despesa")),
            func.coalesce(LancamentoContabil.data_competencia, LancamentoContabil.data_lancamento) <= datetime.utcnow(),
            or_(LancamentoContabil.id_titulo.in_(do_evento), and_(PartidaContabil.id_centro_custo.isnot(None), PartidaContabil.id_centro_custo == evento.id_centro_custo)),
        )
        .all()
    )
    de_outro = _titulos_de_outro_evento(db, {l[1] for l in linhas if l[1] is not None}, do_evento)
    return [l[2:] for l in linhas if l[1] not in de_outro]


def gerar_fechamento_evento(db: Session, *, id_evento: int, id_usuario: Optional[int] = None) -> FechamentoEvento:
    evento = servico_eventos.obter_evento(db, id_evento)
    contextos = _ids_contexto_do_evento(db, id_evento)

    total_inscritos = 0
    ids_pessoas_presentes: set[int] = set()
    for contexto_tipo, id_contexto in contextos:
        total_inscritos += (
            db.query(Inscricao)
            .filter(Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto, Inscricao.status != CANCELADO)
            .count()
        )
        for (id_pessoa,) in db.query(RegistroPresenca.id_pessoa).filter(
            RegistroPresenca.contexto_tipo == contexto_tipo, RegistroPresenca.id_contexto == id_contexto,
        ).distinct():
            ids_pessoas_presentes.add(id_pessoa)

    total_arrecadado = Decimal("0")
    total_custos = Decimal("0")
    for tipo_conta, tipo_partida, valor, _registrado_em in _partidas_do_evento(db, evento):
        if tipo_conta == "Receita":
            total_arrecadado += -valor if tipo_partida == DEBITO else valor
        else:
            total_custos += valor if tipo_partida == DEBITO else -valor

    fechamento = FechamentoEvento(
        id_evento=id_evento, total_inscritos=total_inscritos, total_presentes=len(ids_pessoas_presentes),
        total_arrecadado=total_arrecadado, total_custos=total_custos, resultado=total_arrecadado - total_custos,
        id_usuario_geracao=id_usuario,
    )
    db.add(fechamento)
    db.commit()
    db.refresh(fechamento)
    return fechamento


def resumo_para_auditoria(fechamento: FechamentoEvento) -> dict:
    return {
        "id_evento": fechamento.id_evento, "total_inscritos": fechamento.total_inscritos, "total_presentes": fechamento.total_presentes,
        "total_arrecadado": str(fechamento.total_arrecadado), "total_custos": str(fechamento.total_custos), "resultado": str(fechamento.resultado),
    }


def listar_fechamentos_evento(db: Session, *, id_evento: int) -> list[FechamentoEvento]:
    return (
        db.query(FechamentoEvento)
        .filter(FechamentoEvento.id_evento == id_evento)
        .order_by(FechamentoEvento.gerado_em.desc())
        .all()
    )


def fechar_eventos_encerrados_sem_fechamento(db: Session) -> list[dict]:
    """v4.9 - varredura periódica (ver scripts/fechar_eventos_encerrados.py e o workflow agendado,
    mesmo padrão de app/services/vagas.py::expirar_promocoes_vencidas): todo evento com
    `data_hora_fim` (ou `data_hora_inicio`, quando o evento não declarou fim) no passado e que
    ainda não tem nenhum `FechamentoEvento` ganha um, automaticamente. Se a tesouraria registrar
    alguma coisa do evento depois disso (o Pix que chegou, uma devolução, um estorno), a rodada
    seguinte gera outro retrato: o último é sempre o que bate com o razão. Evento adiado ou cancelado
    não aconteceu e não é fechado sozinho (o botão do painel continua gerando)."""
    agora = datetime.utcnow()
    candidatos = (
        db.query(Evento)
        .filter(
            ((Evento.data_hora_fim.isnot(None)) & (Evento.data_hora_fim < agora))
            | ((Evento.data_hora_fim.is_(None)) & (Evento.data_hora_inicio < agora))
        )
        .filter(or_(Evento.status.is_(None), Evento.status.notin_((STATUS_EVENTO_ADIADO, STATUS_EVENTO_CANCELADO))))
        .all()
    )
    resultado = []
    for evento in candidatos:
        ultimos = listar_fechamentos_evento(db, id_evento=evento.id_evento)
        if ultimos and not any(registrado_em and registrado_em > ultimos[0].gerado_em for *_, registrado_em in _partidas_do_evento(db, evento)):
            continue
        fechamento = gerar_fechamento_evento(db, id_evento=evento.id_evento, id_usuario=None)
        # v4.10 - o mesmo ciclo diário que fecha o financeiro do evento também convida quem
        # participou a responder a pesquisa de satisfação - nunca um agendamento próprio (é o
        # mesmo "evento encerrado" que dispara os dois).
        if not ultimos:
            servico_pesquisa_satisfacao.gerar_convites(db, id_evento=evento.id_evento)
        registrar_auditoria(
            db, None, "fechamentos_evento", "CREATE", id_registro_afetado=fechamento.id_fechamento, dados_depois={"origem": "rotina diária", **resumo_para_auditoria(fechamento)},
        )
        resultado.append({"id_evento": evento.id_evento, "id_fechamento": fechamento.id_fechamento, "resultado": fechamento.resultado})
    return resultado
