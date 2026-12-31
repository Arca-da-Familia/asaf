"""A troca do Presidente em duas pessoas (resposta do Presidente, 30/12/2026). Quem registra mandatos PEDE a troca (no encerramento, na posse do eleito ou na
Ata) e nada muda; outra pessoa da Diretoria Executiva, com o login, o segundo passo e a senha dela, CONFIRMA, e só então o mandato antigo termina e o novo
começa, na mesma gravação. Quem pediu e quem vai assumir não confirmam.

Ficam de fora, e valem na hora: o primeiro Presidente do sistema (a primeira carga) e o mandato antigo, já vencido, cadastrado como histórico."""
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado
from app.models.core import Usuario
from app.models.mandatos import AGUARDANDO, CANCELADA, CONFIRMADA, ELEICAO, RECUSADA, Mandato, TrocaDaPresidencia
from app.routers.auth import conferir_a_senha_atual
from app.schemas.mandatos import ConfirmarComSenha, MandatoCriar, QuemAssumeAPresidencia, RecusarTroca
from app.security import get_current_user, usuario_tem_permissao
from app.services import fotos_da_diretoria
from app.services.fuso import hoje_em_belem
from app.services.mandatos import (
    ORGAO_DIRETORIA,
    PRESIDENTE,
    contas_da_diretoria,
    em_exercicio_na_diretoria,
    esperar_a_vez_nos_mandatos,
    ja_houve_em_exercicio,
    pode_registrar_mandatos,
)
from app.services.notificacoes_painel import notificar
from app.services.posse import (
    auditar_posse,
    dar_posse,
    dar_posse_a_quem_assume,
    exigir_quem_registre_com_acesso,
    marcar_o_fim,
    prazo_do_mandato,
    serializar_mandato,
)
from app.services.protecao_publica import ip_publico

router = APIRouter(prefix="/api/mandatos/troca-da-presidencia")

RECUSA_DE_QUEM_NAO_E_DA_DIRETORIA = "Só quem está em exercício na Diretoria Executiva confirma ou recusa a troca do Presidente."
RECUSA_DE_QUEM_PEDIU = "A confirmação é de outra pessoa da Diretoria: quem pediu a troca e quem vai assumir a Presidência não a confirmam nem recusam."
ONDE_CONFIRMAR = "/perfil?parte=cargos"  # toda pessoa da Diretoria abre o próprio perfil; a tela de Mandatos, não


def _nome(db: Session, id_associado: int) -> str:
    return db.query(Associado).filter(Associado.id_associado == id_associado).one().nome_completo


def a_espera(db: Session) -> Optional[TrocaDaPresidencia]:
    return db.query(TrocaDaPresidencia).filter(TrocaDaPresidencia.situacao == AGUARDANDO).first()


def quem_pode_confirmar(db: Session, troca: TrocaDaPresidencia) -> set[int]:
    """As contas que podem ser a segunda pessoa: a Diretoria Executiva em exercício, com conta ativa, menos quem pediu e quem assume (pela PESSOA, não pelo
    número do cadastro)."""
    de_fora = {i for (i,) in db.query(Associado.id_pessoa).filter(
        (Associado.id_usuario == troca.id_usuario_pediu) | (Associado.id_associado == troca.id_associado_que_assume)
    )}
    return {i for (i,) in db.query(Associado.id_usuario).filter(
        Associado.id_usuario.in_(contas_da_diretoria(db)), Associado.id_usuario != troca.id_usuario_pediu, Associado.id_pessoa.notin_(de_fora),
    )}


def e_troca(db: Session, dados: MandatoCriar) -> bool:
    """Esta posse troca o Presidente, e por isso espera a segunda pessoa?"""
    return (dados.orgao_codigo, dados.cargo_codigo) == (ORGAO_DIRETORIA, PRESIDENTE) and ja_houve_em_exercicio(db, PRESIDENTE) and (
        prazo_do_mandato(db, dados)[1].date() >= hoje_em_belem()
    )


def _efetivar(db: Session, troca: TrocaDaPresidencia) -> tuple[Optional[Mandato], Mandato]:
    """O fim do mandato antigo e a posse do novo, com todas as conferências, sem gravar em definitivo. Devolve (quem esta troca encerrou, quem entrou)."""
    quem_pediu, fim = db.get(Usuario, troca.id_usuario_pediu), troca.data_fim_previsto and troca.data_fim_previsto.date()
    if troca.motivo == ELEICAO:
        sai, novo = None, dar_posse(db, quem_pediu, MandatoCriar(
            id_associado=troca.id_associado_que_assume, orgao_codigo=ORGAO_DIRETORIA, cargo_codigo=PRESIDENTE, data_inicio=troca.data_inicio.date(),
            data_fim_previsto=fim, ato_origem=troca.referencia_ato,
        ))
    else:
        sai = db.get(Mandato, troca.id_mandato_que_sai)
        if not sai.vigente():
            raise HTTPException(status_code=409, detail="O mandato de quem sai já terminou: cancele este pedido e registre a posse do novo Presidente.")
        marcar_o_fim(db, sai, troca.motivo, troca.referencia_ato)
        novo = dar_posse_a_quem_assume(
            db, quem_pediu, sai, QuemAssumeAPresidencia(id_associado=troca.id_associado_que_assume, forma=troca.forma, data_fim_previsto=fim), troca.referencia_ato,
        )
    exigir_quem_registre_com_acesso(db, novo)
    return sai, novo


def _avisar(db: Session, contas, titulo: str, texto: str) -> None:
    notificar(db, contas, tipo="troca_do_presidente", titulo=titulo, texto=texto, link=ONDE_CONFIRMAR)


def pedir(
    db: Session, usuario: Usuario, *, motivo: str, id_associado_que_assume: int, forma: str, sai: Optional[Mandato] = None, referencia_ato: Optional[str] = None,
    inicio: Optional[date] = None, fim: Optional[date] = None,
) -> TrocaDaPresidencia:
    """Confere a troca inteira como se ela valesse agora, desfaz a conferência e deixa só o pedido. Quem chama já entrou na fila dos mandatos e grava depois
    (ver `auditar_o_pedido`); numa recusa, nada do que ele fez fica."""
    if a_espera(db):
        db.rollback()
        raise HTTPException(status_code=409, detail=(
            "Já há uma troca do Presidente esperando a confirmação de outra pessoa da Diretoria. Confirme, recuse ou cancele essa antes de pedir outra."
        ))
    dados = dict(
        id_mandato_que_sai=sai.id_mandato if sai else None, motivo=motivo, referencia_ato=referencia_ato, id_associado_que_assume=id_associado_que_assume,
        forma=forma, data_inicio=inicio and datetime.combine(inicio, datetime.min.time()), data_fim_previsto=fim and datetime.combine(fim, datetime.min.time()),
        id_usuario_pediu=usuario.id_usuario, pedida_em=datetime.utcnow(), situacao=AGUARDANDO,
    )
    ensaio = db.begin_nested()
    try:
        _efetivar(db, TrocaDaPresidencia(**dados))
    except Exception:
        db.rollback()
        raise
    ensaio.rollback()
    troca = TrocaDaPresidencia(**dados)
    confirmam = quem_pode_confirmar(db, troca)
    if not confirmam:
        db.rollback()
        raise HTTPException(status_code=400, detail=(
            "Nada foi gravado: a troca do Presidente precisa da confirmação de outra pessoa da Diretoria Executiva, e nenhuma outra tem acesso ao sistema. "
            "Antes, registre alguém num cargo da Diretoria, já com acesso (em Associados, \"Conceder acesso\")."
        ))
    db.add(troca)
    db.flush()
    _avisar(db, sorted(confirmam), "Confirme a troca do Presidente", (
        f"{_nome(db, id_associado_que_assume)} vai assumir a Presidência ({motivo.lower()}). A troca só vale depois que uma segunda pessoa da Diretoria "
        "confirmar, em Meu perfil > Meus cargos."
    ))
    return troca


def pedir_a_posse(db: Session, usuario: Usuario, dados: MandatoCriar) -> TrocaDaPresidencia:
    inicio, fim = prazo_do_mandato(db, dados)
    return pedir(
        db, usuario, sai=next(iter(em_exercicio_na_diretoria(db, PRESIDENTE)), None), motivo=ELEICAO, id_associado_que_assume=dados.id_associado, forma="ELEITO",
        referencia_ato=dados.ato_origem, inicio=inicio.date(), fim=fim.date(),
    )


def auditar_o_pedido(db: Session, usuario: Usuario, troca: TrocaDaPresidencia, request: Request) -> dict:
    """Grava o pedido junto com a linha da Auditoria e devolve o que a tela mostra."""
    registrar_auditoria(
        db, usuario, "trocas_da_presidencia", "TROCA_PEDIDA", id_registro_afetado=troca.id_troca,
        dados_depois={"motivo": troca.motivo, "forma": troca.forma, "id_mandato_que_sai": troca.id_mandato_que_sai,
                      "id_associado_que_assume": troca.id_associado_que_assume, "referencia_ato": troca.referencia_ato},
        ip_origem=ip_publico(request),
    )
    return {"troca_pedida": serializar(db, usuario, troca)}


def _e_quem_sai(db: Session, usuario: Usuario, troca: TrocaDaPresidencia) -> bool:
    return db.query(Mandato.id_mandato).join(Associado, Associado.id_associado == Mandato.id_associado).filter(
        Mandato.id_mandato == troca.id_mandato_que_sai, Associado.id_usuario == usuario.id_usuario,
    ).first() is not None


def _quem_cancela(db: Session, usuario: Usuario, troca: TrocaDaPresidencia) -> bool:
    """Quem pediu desiste do pedido. Se quem pediu já não registra mandatos, outra pessoa que registra cancela, menos o Presidente que está saindo."""
    if usuario.id_usuario == troca.id_usuario_pediu:
        return True
    quem_pediu = db.get(Usuario, troca.id_usuario_pediu)
    return not (quem_pediu.ativo and pode_registrar_mandatos(db, quem_pediu)) and pode_registrar_mandatos(db, usuario) and not _e_quem_sai(db, usuario, troca)


def serializar(db: Session, usuario: Usuario, troca: TrocaDaPresidencia) -> dict:
    sai = db.get(Mandato, troca.id_mandato_que_sai) if troca.id_mandato_que_sai else None
    pediu = db.query(Associado).filter(Associado.id_usuario == troca.id_usuario_pediu).first()
    confirma = usuario.id_usuario in quem_pode_confirmar(db, troca)
    return {
        "id_troca": troca.id_troca, "motivo": troca.motivo, "forma": troca.forma, "referencia_ato": troca.referencia_ato, "pedida_em": troca.pedida_em,
        "quem_sai": _nome(db, sai.id_associado) if sai else None, "quem_assume": _nome(db, troca.id_associado_que_assume),
        "quem_pediu": pediu.nome_completo if pediu else None, "data_inicio": troca.data_inicio, "data_fim_previsto": troca.data_fim_previsto,
        # o texto de quem renuncia, para quem vai decidir abrir (ver `renuncia_ao_cargo.ler_a_declaracao`)
        "id_mandato_da_declaracao": sai.id_mandato if sai and sai.declaracao_de_renuncia and confirma else None,
        "pode_confirmar": confirma, "pode_recusar": confirma and not _e_quem_sai(db, usuario, troca), "pode_cancelar": _quem_cancela(db, usuario, troca),
    }


@router.get("", summary="A troca do Presidente que espera a segunda pessoa, se houver")
def ver_a_troca(db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    if not (usuario.id_usuario in contas_da_diretoria(db) or pode_registrar_mandatos(db, usuario) or usuario_tem_permissao(db, usuario, "governanca")):
        raise HTTPException(status_code=403, detail="Só a Diretoria em exercício vê a troca do Presidente.")
    troca = a_espera(db)
    return {"troca": serializar(db, usuario, troca) if troca else None}


def _da_diretoria_ou_403(db: Session, usuario: Usuario) -> None:
    if usuario.id_usuario not in contas_da_diretoria(db):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_NAO_E_DA_DIRETORIA)


def _a_espera_ou_recusa(db: Session, id_troca: int) -> TrocaDaPresidencia:
    troca = db.get(TrocaDaPresidencia, id_troca)
    if troca is None:
        raise HTTPException(status_code=404, detail="Pedido de troca não encontrado.")
    if troca.situacao != AGUARDANDO:
        raise HTTPException(status_code=409, detail=f"Este pedido de troca já terminou (situação: {troca.situacao.lower()}).")
    return troca


def _decidir(db: Session, usuario: Usuario, troca: TrocaDaPresidencia, situacao: str) -> None:
    troca.situacao, troca.id_usuario_decidiu, troca.decidida_em = situacao, usuario.id_usuario, datetime.utcnow()
    if situacao != CONFIRMADA and troca.id_mandato_que_sai:  # a renúncia que não aconteceu: o texto dela não tem por que ficar
        db.get(Mandato, troca.id_mandato_que_sai).declaracao_de_renuncia = None


@router.post("/{id_troca}/confirmar", summary="Confirmar a troca do Presidente: a segunda pessoa, com a senha dela")
def confirmar(id_troca: int, dados: ConfirmarComSenha, request: Request, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    _da_diretoria_ou_403(db, usuario)
    conferir_a_senha_atual(db, usuario, dados.senha, "Senha incorreta.")
    esperar_a_vez_nos_mandatos(db)
    _da_diretoria_ou_403(db, usuario)  # de novo, já na vez: o cargo de quem esperava pode ter acabado
    troca = _a_espera_ou_recusa(db, id_troca)
    if usuario.id_usuario not in quem_pode_confirmar(db, troca):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_PEDIU)
    try:
        sai, novo = _efetivar(db, troca)
    except Exception:
        db.rollback()
        raise
    _decidir(db, usuario, troca, CONFIRMADA)
    troca.id_mandato_novo = novo.id_mandato
    _avisar(db, {*contas_da_diretoria(db), troca.id_usuario_pediu}, "A troca do Presidente foi confirmada", (
        f"{_nome(db, novo.id_associado)} é Presidente a partir de {novo.data_inicio:%d/%m/%Y}, com mandato até {novo.data_fim_previsto:%d/%m/%Y}."
    ))
    ip = ip_publico(request)
    registrar_auditoria(  # grava tudo junto: o fim do antigo, a posse, a decisão e os avisos
        db, usuario, "trocas_da_presidencia", "TROCA_CONFIRMADA", id_registro_afetado=troca.id_troca,
        dados_depois={"id_mandato_novo": novo.id_mandato, "id_mandato_que_sai": troca.id_mandato_que_sai, "id_usuario_pediu": troca.id_usuario_pediu}, ip_origem=ip,
    )
    foto_apagada, no_lugar_de = False, {}
    if sai:
        no_lugar_de = {"no_lugar_do_mandato": sai.id_mandato}
        registrar_auditoria(
            db, usuario, "mandatos", "ENCERRADO", id_registro_afetado=sai.id_mandato, ip_origem=ip,
            dados_depois={"motivo": troca.motivo, "referencia_ato": troca.referencia_ato, "id_mandato_de_quem_assumiu": novo.id_mandato},
        )
        foto_apagada = fotos_da_diretoria.apagar_foto_se_sem_mandato(db, sai.id_associado, usuario=usuario, ip=ip)
    auditar_posse(db, usuario, novo, request, forma=troca.forma, id_troca=troca.id_troca, **no_lugar_de)
    return {"quem_assumiu": {**serializar_mandato(novo), "nome": _nome(db, novo.id_associado)}, "foto_apagada": foto_apagada}


@router.post("/{id_troca}/recusar", summary="Recusar a troca do Presidente, com o motivo")
def recusar(id_troca: int, dados: RecusarTroca, request: Request, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    esperar_a_vez_nos_mandatos(db)
    _da_diretoria_ou_403(db, usuario)
    troca = _a_espera_ou_recusa(db, id_troca)
    if usuario.id_usuario not in quem_pode_confirmar(db, troca):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_PEDIU)
    if _e_quem_sai(db, usuario, troca):
        raise HTTPException(status_code=403, detail="O Presidente que está saindo pode confirmar a troca, mas a recusa é de outra pessoa da Diretoria.")
    _decidir(db, usuario, troca, RECUSADA)
    troca.motivo_recusa = dados.motivo
    _avisar(db, [troca.id_usuario_pediu], "A troca do Presidente foi recusada", f"Nada mudou nos mandatos. Motivo: {dados.motivo}")
    registrar_auditoria(db, usuario, "trocas_da_presidencia", "TROCA_RECUSADA", id_registro_afetado=troca.id_troca, ip_origem=ip_publico(request))
    return {"mensagem": "Troca recusada. Nada mudou nos mandatos."}


@router.post("/{id_troca}/cancelar", summary="Cancelar o pedido de troca do Presidente: quem pediu")
def cancelar(id_troca: int, request: Request, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    esperar_a_vez_nos_mandatos(db)
    da_diretoria = usuario.id_usuario in contas_da_diretoria(db)
    troca = db.get(TrocaDaPresidencia, id_troca)
    if not da_diretoria and (troca is None or not _quem_cancela(db, usuario, troca)):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_NAO_E_DA_DIRETORIA)  # igual para o pedido que existe e o que não existe
    troca = _a_espera_ou_recusa(db, id_troca)
    if not _quem_cancela(db, usuario, troca):
        raise HTTPException(status_code=403, detail="Só quem pediu a troca cancela o pedido.")
    _decidir(db, usuario, troca, CANCELADA)
    _avisar(db, sorted(quem_pode_confirmar(db, troca)), "O pedido de troca do Presidente foi cancelado", "Nada mudou nos mandatos.")
    registrar_auditoria(db, usuario, "trocas_da_presidencia", "TROCA_CANCELADA", id_registro_afetado=troca.id_troca, ip_origem=ip_publico(request))
    return {"mensagem": "Pedido cancelado. Nada mudou nos mandatos."}
