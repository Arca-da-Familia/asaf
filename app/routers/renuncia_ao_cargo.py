"""A renúncia ao próprio cargo (resposta do Presidente, 30/12/2026): a pessoa vê os seus cargos em Meu perfil, escreve por que renuncia, lê os avisos, digita a
senha e confirma; a Diretoria fica sabendo pelo sino. Vale na hora, menos a do Presidente: quem assume é o Vice-Presidente em exercício (Estatuto, art. 21) e,
como toda troca do Presidente, espera a confirmação de outra pessoa da Diretoria. Até lá ele continua Presidente e pode desistir.

O texto é dado pessoal: leem a própria pessoa, quem registra mandatos e, enquanto a troca espera, quem pode confirmá-la. Não vai para o sino nem para a
Auditoria, e sai 5 anos depois (regra de guarda `declaracoes_de_renuncia`)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo, Usuario
from app.models.mandatos import RENUNCIA, Mandato
from app.routers import troca_da_presidencia
from app.routers.auth import conferir_a_senha_atual
from app.routers.mandatos import encerrar
from app.schemas.mandatos import Renunciar
from app.security import get_current_user
from app.services.avisos_de_mandato import notificar_sobre_mandato
from app.services.mandatos import (
    ORGAO_DIRETORIA,
    PRESIDENTE,
    VICE_PRESIDENTES,
    contas_da_diretoria,
    em_exercicio_na_diretoria,
    esperar_a_vez_nos_mandatos,
    pode_registrar_mandatos,
)
from app.services.protecao_publica import ip_publico
from app.services.troca_da_presidencia import a_espera, quem_pode_confirmar

router = APIRouter(prefix="/api/mandatos")

RECUSA_DO_CARGO_DE_OUTRO = "Só a própria pessoa renuncia ao cargo que está ocupando."


def _da_presidencia(m: Mandato) -> bool:
    return (m.orgao_codigo, m.cargo_codigo) == (ORGAO_DIRETORIA, PRESIDENTE)


def _meus(db: Session, usuario: Usuario) -> list[Mandato]:
    return [
        m for m in db.query(Mandato).join(Associado, Associado.id_associado == Mandato.id_associado)
        .filter(Associado.id_usuario == usuario.id_usuario).order_by(Mandato.data_inicio).all() if m.vigente()
    ]


def _meu_ou_403(db: Session, usuario: Usuario, id_mandato: int) -> Mandato:
    meu = next((m for m in _meus(db, usuario) if m.id_mandato == id_mandato), None)
    if meu is None:
        raise HTTPException(status_code=403, detail=RECUSA_DO_CARGO_DE_OUTRO)  # igual para o mandato que existe e o que não existe
    return meu


def _cargo(db: Session, codigo: str) -> str:
    rotulo = db.query(OpcaoCatalogo.rotulo).join(Catalogo, Catalogo.id_catalogo == OpcaoCatalogo.id_catalogo).filter(
        Catalogo.chave == "titulo_cargo", OpcaoCatalogo.codigo == codigo,
    ).scalar()
    return rotulo or codigo


def _vice_que_assume(db: Session, do_presidente: Mandato) -> Optional[Associado]:
    """O 1º Vice-Presidente em exercício; na falta dele, o 2º (Estatuto, art. 21)."""
    vices = sorted(em_exercicio_na_diretoria(db, *VICE_PRESIDENTES), key=lambda m: VICE_PRESIDENTES.index(m.cargo_codigo))
    return next((db.get(Associado, m.id_associado) for m in vices if m.id_associado != do_presidente.id_associado), None)


@router.get("/meus", summary="Os cargos que a pessoa logada ocupa agora")
def meus_cargos(db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    resposta = []
    for m in _meus(db, usuario):
        vice = _vice_que_assume(db, m) if _da_presidencia(m) else None
        resposta.append({
            "id_mandato": m.id_mandato, "cargo": _cargo(db, m.cargo_codigo), "data_inicio": m.data_inicio, "data_fim_previsto": m.data_fim_previsto,
            "da_presidencia": _da_presidencia(m), "quem_assume": vice.nome_completo if vice else None,
        })
    return resposta


@router.post("/{id_mandato}/renunciar", summary="Renunciar ao próprio cargo, com o texto e a senha")
def renunciar(id_mandato: int, dados: Renunciar, request: Request, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    _meu_ou_403(db, usuario, id_mandato)
    conferir_a_senha_atual(db, usuario, dados.senha, "Senha incorreta.", dizer_o_que_resta=True)
    esperar_a_vez_nos_mandatos(db)
    mandato = _meu_ou_403(db, usuario, id_mandato)  # de novo, já na vez
    if _da_presidencia(mandato):
        vice = _vice_que_assume(db, mandato)
        if vice is None:
            db.rollback()
            raise HTTPException(status_code=400, detail=(
                "A Presidência não pode ficar vaga e não há Vice-Presidente em exercício para assumir. Antes, em Governança > Mandatos, registre um "
                "Vice-Presidente, ou peça a troca pelo novo Presidente eleito."
            ))
        troca = troca_da_presidencia.pedir(db, usuario, sai=mandato, motivo=RENUNCIA, id_associado_que_assume=vice.id_associado, forma="INTERINO")
        mandato.declaracao_de_renuncia = dados.declaracao
        return {"situacao": "AGUARDANDO", "troca": troca_da_presidencia.auditar_o_pedido(db, usuario, troca, request)["troca_pedida"]}

    cargo, nome = _cargo(db, mandato.cargo_codigo), db.get(Associado, mandato.id_associado).nome_completo
    mandato.declaracao_de_renuncia = dados.declaracao
    notificar_sobre_mandato(
        db, sorted(contas_da_diretoria(db) - {usuario.id_usuario}), tipo="renuncia_ao_cargo", titulo=f"Renúncia: {cargo}, {nome}",
        texto=f"{nome} renunciou ao cargo ({cargo}), e a renúncia já vale. Vejam quem assume e registrem a posse em Governança > Mandatos.",
    )
    resposta = encerrar(db, usuario, mandato, RENUNCIA, request)  # grava tudo junto; numa recusa, desfaz tudo
    return {"situacao": "ENCERRADO", "foto_apagada": resposta["foto_apagada"]}


@router.get("/{id_mandato}/declaracao-de-renuncia", summary="O texto de quem renunciou ao cargo")
def ler_a_declaracao(id_mandato: int, request: Request, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    mandato, troca = db.get(Mandato, id_mandato), a_espera(db)
    propria = mandato is not None and db.query(Associado.id_associado).filter(
        Associado.id_associado == mandato.id_associado, Associado.id_usuario == usuario.id_usuario,
    ).first() is not None
    vai_decidir = troca is not None and troca.id_mandato_que_sai == id_mandato and usuario.id_usuario in quem_pode_confirmar(db, troca)
    if not (propria or vai_decidir or pode_registrar_mandatos(db, usuario)):
        raise HTTPException(status_code=403, detail="Só a própria pessoa e quem registra mandatos leem a declaração de renúncia.")
    if mandato is None or not mandato.declaracao_de_renuncia:
        raise HTTPException(status_code=404, detail="Este mandato não tem declaração de renúncia guardada.")
    texto = mandato.declaracao_de_renuncia
    if not propria:
        registrar_auditoria(db, usuario, "mandatos", "DECLARACAO_DE_RENUNCIA_LIDA", id_registro_afetado=id_mandato, ip_origem=ip_publico(request))
    return {"declaracao": texto}
