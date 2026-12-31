"""As regras do pedido de troca do Presidente (respostas do Presidente, 30/12/2026): quem pode ser a segunda pessoa e até quando o pedido vale.

A segunda pessoa está em exercício na Diretoria Executiva e tem acesso ao sistema há pelo menos 30 dias (configuração), contados do dia em que isso foi
REGISTRADO, não da data escrita na posse; quem é reconduzido conta desde o primeiro mandato seguido. E não recebeu o cargo nem o acesso de quem pediu a troca
nos 30 dias antes do pedido. Quem ainda não completou o prazo aparece na tela com o dia a partir do qual confirma, e o sino o chama nesse dia.

O pedido vence em 30 dias (configuração). Vencido, não se confirma mais e outro pode ser feito; a rotina dos avisos o encerra."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.config_cache import numero
from app.models.associados import Associado
from app.models.core import Usuario
from app.models.mandatos import AGUARDANDO, CONFIRMADA, ELEICAO, VENCIDA, Mandato, TrocaDaPresidencia
from app.models.notificacoes_painel import NotificacaoPainel
from app.services.fuso import hoje_em_belem
from app.services.mandatos import ORGAO_DIRETORIA, contas_da_diretoria, esperar_a_vez_nos_mandatos
from app.services.notificacoes_painel import notificar

DIAS_NO_CARGO, DIAS_DE_VALIDADE, DIAS_PADRAO, DIAS_MINIMO = "DIAS_PARA_CONFIRMAR_TROCA_DO_PRESIDENTE", "DIAS_DE_VALIDADE_DA_TROCA_DO_PRESIDENTE", 30, 7
ONDE_CONFIRMAR = "/perfil?parte=cargos"  # toda pessoa da Diretoria abre o próprio perfil; a tela de Mandatos, não
AVISO, CHAMADO = "troca_do_presidente", "Confirme a troca do Presidente"
MARCOS_DO_LEMBRETE = (7, 1)


@dataclass(frozen=True)
class SegundaPessoa:
    id_usuario: int
    nome: str
    a_partir_de: datetime  # quando completa o prazo no cargo e com acesso
    recebeu_de_quem_pediu: bool  # nunca confirma ESTE pedido

    def pode(self, agora: datetime) -> bool:
        return not self.recebeu_de_quem_pediu and self.a_partir_de <= agora


def nome_do_associado(db: Session, id_associado: int) -> str:
    return db.query(Associado).filter(Associado.id_associado == id_associado).one().nome_completo


def dias_no_cargo(db: Session) -> int:
    from app.security import BANCO_DE_HOMOLOGACAO, _nome_do_banco  # import local: app.security importa os mandatos

    # na homologação, os robôs trocam os cargos no próprio dia: lá a configuração pode ir a zero
    return numero(db, DIAS_NO_CARGO, DIAS_PADRAO, 0 if _nome_do_banco(db) == BANCO_DE_HOMOLOGACAO else DIAS_MINIMO)


def vence_em(db: Session, troca: TrocaDaPresidencia) -> datetime:
    return troca.pedida_em + timedelta(days=numero(db, DIAS_DE_VALIDADE, DIAS_PADRAO, DIAS_MINIMO))


def ultimo_dia_para_confirmar(db: Session, troca: TrocaDaPresidencia) -> date:
    """O último dia do pedido; na eleição, no máximo o último dia do Presidente atual (depois dele, a ASAF fica sem Presidente no sistema)."""
    ultimo = hoje_em_belem(vence_em(db, troca))
    fim = _fim_do_atual(db, troca)
    return min(ultimo, fim) if fim else ultimo


def _fim_do_atual(db: Session, troca: TrocaDaPresidencia) -> Optional[date]:
    sai = db.get(Mandato, troca.id_mandato_que_sai) if troca.motivo == ELEICAO and troca.id_mandato_que_sai else None
    return sai.data_fim_previsto.date() if sai else None


def a_espera(db: Session, agora: Optional[datetime] = None) -> Optional[TrocaDaPresidencia]:
    troca = _aguardando(db)
    return troca if troca and vence_em(db, troca) > (agora or datetime.utcnow()) else None


def _aguardando(db: Session) -> Optional[TrocaDaPresidencia]:
    return db.query(TrocaDaPresidencia).filter(TrocaDaPresidencia.situacao == AGUARDANDO).first()


def _registrado_em(m: Mandato) -> datetime:
    """Desde quando este mandato vale E está no sistema: a posse com data antiga conta do dia em que foi registrada."""
    return max(m.comeca_em, m.criado_em or m.comeca_em)


def _entrada_na_diretoria(da_pessoa: list[Mandato], agora: datetime) -> Mandato:
    """O primeiro da sequência de mandatos sem intervalo que chega até hoje."""
    primeiro = min((m for m in da_pessoa if m.vigente(agora)), key=_registrado_em)
    while anteriores := [m for m in da_pessoa if _registrado_em(m) < _registrado_em(primeiro) and m.vigente(primeiro.comeca_em - timedelta(days=1))]:
        primeiro = min(anteriores, key=_registrado_em)
    return primeiro


def segundas_pessoas(db: Session, troca: TrocaDaPresidencia, agora: Optional[datetime] = None) -> list[SegundaPessoa]:
    """A Diretoria Executiva em exercício com conta ativa, menos quem pediu e quem assume (pela PESSOA, não pelo número do cadastro), e desde quando cada
    um confirma."""
    agora, prazo = agora or datetime.utcnow(), timedelta(days=dias_no_cargo(db))
    de_fora = {i for (i,) in db.query(Associado.id_pessoa).filter(
        (Associado.id_usuario == troca.id_usuario_pediu) | (Associado.id_associado == troca.id_associado_que_assume)
    )}
    resposta = []
    for conta, pessoa in db.query(Usuario, Associado).join(Associado, Associado.id_usuario == Usuario.id_usuario).filter(
        Usuario.id_usuario.in_(contas_da_diretoria(db, agora)), Usuario.id_usuario != troca.id_usuario_pediu, Associado.id_pessoa.notin_(de_fora),
    ).order_by(Associado.id_associado).all():
        entrada = _entrada_na_diretoria(
            db.query(Mandato).filter(Mandato.id_associado == pessoa.id_associado, Mandato.orgao_codigo == ORGAO_DIRETORIA).all(), agora,
        )
        recebidos = (
            (_registrado_em(entrada), entrada.id_usuario_criacao), (conta.acesso_desde or conta.data_criacao or datetime.min, conta.id_usuario_deu_acesso),
        )
        resposta.append(SegundaPessoa(
            conta.id_usuario, pessoa.nome_completo, max(quando for quando, _ in recebidos) + prazo,
            any(de == troca.id_usuario_pediu and quando > troca.pedida_em - prazo for quando, de in recebidos),
        ))
    return resposta


def quem_pode_confirmar(db: Session, troca: TrocaDaPresidencia, agora: Optional[datetime] = None) -> set[int]:
    agora = agora or datetime.utcnow()
    return {p.id_usuario for p in segundas_pessoas(db, troca, agora) if p.pode(agora)}


def por_que_ninguem_confirma(db: Session, pessoas: list[SegundaPessoa]) -> str:
    """O pedido que ninguém poderia confirmar enquanto vale: o que falta e o que fazer."""
    comeco = "Nada foi gravado: a troca do Presidente precisa da confirmação de outra pessoa da Diretoria Executiva"
    dias = dias_no_cargo(db)
    if not pessoas:
        return (
            f"{comeco}, e nenhuma outra tem acesso ao sistema. Antes, registre alguém num cargo da Diretoria, já com acesso (em Associados, \"Conceder "
            f"acesso\"): essa pessoa confirma depois de {dias} dias no cargo e com acesso."
        )
    primeira = min(pessoas, key=lambda p: p.a_partir_de)
    return (
        f"{comeco} que tenha {dias} dias no cargo e com acesso, e que não os tenha recebido de quem pede. Com o seu pedido, a primeira será {primeira.nome}, a "
        f"partir de {hoje_em_belem(primeira.a_partir_de):%d/%m/%Y}: peça nesse dia. Antes disso, outra pessoa que registra mandatos (o Presidente ou o 1º "
        "Secretário) pode fazer o pedido."
    )


def quem_confirma_por_extenso(db: Session, troca: TrocaDaPresidencia) -> str:
    agora = datetime.utcnow()
    return ", ".join(
        p.nome + ("" if p.pode(agora) else f" (a partir de {hoje_em_belem(p.a_partir_de):%d/%m/%Y})")
        for p in segundas_pessoas(db, troca, agora) if not p.recebeu_de_quem_pediu
    )


def avisar(db: Session, contas, titulo: str, texto: str, tipo: str = AVISO) -> int:
    return notificar(db, contas, tipo=tipo, titulo=titulo, texto=texto, link=ONDE_CONFIRMAR)


def chamar_quem_confirma(db: Session, troca: TrocaDaPresidencia, contas) -> int:
    return avisar(db, sorted(contas), CHAMADO, (
        f"{nome_do_associado(db, troca.id_associado_que_assume)} vai assumir a Presidência ({troca.motivo.lower()}). A troca só vale depois que uma segunda "
        "pessoa da Diretoria confirmar, em Meu perfil > Meus cargos."
    ))


def decidir(db: Session, usuario: Optional[Usuario], troca: TrocaDaPresidencia, situacao: str) -> None:
    troca.situacao, troca.id_usuario_decidiu, troca.decidida_em = situacao, usuario and usuario.id_usuario, datetime.utcnow()
    if situacao != CONFIRMADA and troca.id_mandato_que_sai:  # a renúncia que não aconteceu: o texto dela não tem por que ficar
        db.get(Mandato, troca.id_mandato_que_sai).declaracao_de_renuncia = None


def encerrar_se_venceu(db: Session, agora: Optional[datetime] = None) -> bool:
    """O pedido vencido sai da espera, e quem pediu fica sabendo. Quem chama entrou na fila dos mandatos e grava."""
    troca, agora = _aguardando(db), agora or datetime.utcnow()
    if troca is None or vence_em(db, troca) > agora:
        return False
    decidir(db, None, troca, VENCIDA)
    avisar(db, [troca.id_usuario_pediu], "O pedido de troca do Presidente venceu", "Ninguém confirmou no prazo, e nada mudou nos mandatos. Se a troca ainda vale, peça de novo.")
    registrar_auditoria(db, None, "trocas_da_presidencia", "TROCA_VENCIDA", id_registro_afetado=troca.id_troca, confirmar=False)
    db.flush()
    return True


def rotina(db: Session, agora: datetime) -> int:
    """Parte da rotina dos avisos de mandato: encerra o pedido vencido, chama quem completou o prazo e lembra quando falta pouco. Devolve quantos avisos
    criou. Faz commit."""
    esperar_a_vez_nos_mandatos(db)
    criados = int(encerrar_se_venceu(db, agora))
    troca = a_espera(db, agora)
    if troca:
        podem = quem_pode_confirmar(db, troca, agora)
        criados += chamar_quem_confirma(db, troca, podem - _ja_avisados(db, troca, AVISO, CHAMADO))
        ultimo = ultimo_dia_para_confirmar(db, troca)
        faltam = (ultimo - hoje_em_belem(agora)).days
        if 0 <= faltam <= MARCOS_DO_LEMBRETE[0]:
            tipo, titulo = f"troca_vence_{min(m for m in MARCOS_DO_LEMBRETE if faltam <= m)}", f"Falta confirmar a troca do Presidente até {ultimo:%d/%m/%Y}"
            depois = "a ASAF fica sem Presidente no sistema até a confirmação" if ultimo == _fim_do_atual(db, troca) else "o pedido vence, e é preciso pedir de novo"
            criados += avisar(db, sorted({*podem, troca.id_usuario_pediu} - _ja_avisados(db, troca, tipo, titulo)), titulo, (
                f"Depois desse dia, {depois}. Quem pode confirmar, em Meu perfil > Meus cargos: {quem_confirma_por_extenso(db, troca)}."
            ), tipo)
    db.commit()
    return criados


def _ja_avisados(db: Session, troca: TrocaDaPresidencia, tipo: str, titulo: str) -> set[int]:
    return {i for (i,) in db.query(NotificacaoPainel.id_usuario).filter(
        NotificacaoPainel.tipo == tipo, NotificacaoPainel.titulo == titulo, NotificacaoPainel.criado_em >= troca.pedida_em,
    )}
