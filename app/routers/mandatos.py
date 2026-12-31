"""v2.1 (FASE 2) - Diretoria, Conselho Fiscal e mandatos: quem ocupa qual cargo, vacância e
declaração de conflito de interesse. Registrar e encerrar mandato é do CARGO (v9.6t: o Presidente e o 1º
Secretário em exercício, ver `app/services/mandatos.py::pode_registrar_mandatos`); a foto e o conflito de
interesse, da permissão `governanca`; leitura liberada a qualquer usuário autenticado."""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.services.consentimentos import ApagarFotoDaDiretoria
from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo
from app.models.mandatos import DeclaracaoConflitoInteresse, Mandato
from app.routers import troca_da_presidencia
from app.schemas.mandatos import DeclaracaoConflitoInteresseCriar, MandatoCriar, MandatoEncerrar
from app.security import exigir_permissao, get_current_user
from app.services import fotos_da_diretoria as servico_fotos
from app.services.mandatos import (
    ORGAO_DIRETORIA,
    PRESIDENTE,
    REGISTRADORES,
    em_exercicio_na_diretoria,
    mandatos_vencendo,
    mandatos_vigentes_do_associado,
    pode_registrar_mandatos,
)
from app.services.posse import (
    auditar_posse,
    dar_posse,
    exigir_quem_registra_mandatos,
    exigir_quem_registre_com_acesso,
    marcar_o_fim,
    serializar_mandato,
)

router = APIRouter()
_permissao_governanca = exigir_permissao("governanca")


# ==========================================
# FOTO PÚBLICA DA DIRETORIA (v5.7c) - só com a autorização de uso de imagem; aparece no site enquanto a pessoa tem mandato vigente
# ==========================================
def _rotulo_do_cargo_vigente(db: Session, id_associado: int) -> Optional[str]:
    vigentes = mandatos_vigentes_do_associado(db, id_associado)
    if not vigentes:
        return None
    opcao = (
        db.query(OpcaoCatalogo).join(Catalogo, Catalogo.id_catalogo == OpcaoCatalogo.id_catalogo)
        .filter(Catalogo.chave == "titulo_cargo", OpcaoCatalogo.codigo == vigentes[0].cargo_codigo).first()
    )
    return opcao.rotulo if opcao else None


@router.get("/api/mandatos/associados/{id_associado}/foto-publica", summary="A foto da pessoa para o site (dados, sem o arquivo)")
def ver_foto_da_diretoria(id_associado: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_governanca)):
    associado = servico_fotos._associado(db, id_associado)
    resposta = servico_fotos.para_o_painel(servico_fotos.foto_da_pessoa(db, associado.id_pessoa))
    resposta["aparece_no_site"] = bool(resposta["foto"]) and servico_fotos.pessoa_tem_mandato_vigente(db, associado.id_pessoa)
    return resposta


@router.post("/api/mandatos/associados/{id_associado}/foto-publica", summary="Enviar (ou trocar) a foto da pessoa para o site; exige a autorização de uso de imagem", status_code=201)
async def enviar_foto_da_diretoria(
    id_associado: int, request: Request, arquivo: UploadFile = File(...), autorizacao_imagem: bool = Form(False),
    id_documento_autorizacao: Optional[int] = Form(None), meio: str = Form(""), versao_do_termo: str = Form(""), assinado_em: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(_permissao_governanca),
):
    conteudo = await arquivo.read()
    foto = await run_in_threadpool(
        servico_fotos.salvar_foto, db, usuario, id_associado, conteudo, autorizacao_imagem=autorizacao_imagem,
        id_documento_autorizacao=id_documento_autorizacao, cargo=_rotulo_do_cargo_vigente(db, id_associado), meio=meio, versao_do_termo=versao_do_termo,
        assinado_em=assinado_em,
    )
    registrar_auditoria(
        db, usuario, "fotos_da_diretoria", "FOTO_ENVIADA", id_registro_afetado=foto.id_foto,
        dados_depois={"id_associado": id_associado, "id_documento": id_documento_autorizacao}, ip_origem=request.client.host if request.client else None,
    )
    associado = servico_fotos._associado(db, id_associado)
    resposta = servico_fotos.para_o_painel(foto)
    resposta["aparece_no_site"] = servico_fotos.pessoa_tem_mandato_vigente(db, associado.id_pessoa)
    return resposta


@router.get("/api/mandatos/associados/{id_associado}/foto-publica/arquivo", summary="Ver a foto da pessoa (autenticado; o arquivo fica em área privada)")
async def ver_arquivo_da_foto_da_diretoria(id_associado: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_governanca)):
    associado = servico_fotos._associado(db, id_associado)
    foto = servico_fotos.foto_da_pessoa(db, associado.id_pessoa)
    if not foto:
        raise HTTPException(status_code=404, detail="Esta pessoa não tem foto cadastrada para o site.")
    conteudo = await run_in_threadpool(servico_fotos.ler_arquivo, foto)
    return Response(content=conteudo, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=60"})


@router.delete("/api/mandatos/associados/{id_associado}/foto-publica", summary="Apagar a foto da pessoa (retirou a autorização): some do sistema na hora e do site na próxima publicação")
def apagar_foto_da_diretoria(
    id_associado: int, request: Request, dados: Optional[ApagarFotoDaDiretoria] = Body(None), db: Session = Depends(get_db),
    usuario=Depends(_permissao_governanca),
):
    """A tela só oferece apagar porque a pessoa retirou a autorização (`revogado`, o padrão); o consentimento fica como REVOGADO, com o motivo."""
    dados = dados or ApagarFotoDaDiretoria()
    foto = servico_fotos.apagar_foto(db, id_associado, usuario=usuario, revogado=dados.revogado, motivo=dados.motivo)
    registrar_auditoria(
        db, usuario, "fotos_da_diretoria", "FOTO_APAGADA", id_registro_afetado=foto.id_foto,
        dados_antes={"id_associado": id_associado}, dados_depois={"consentimento_revogado": dados.revogado},
        ip_origem=request.client.host if request.client else None,
    )
    return {"mensagem": "Foto apagada."}


@router.post("/api/mandatos/", summary="Criar mandato (posse em cargo/órgão)")
def criar_mandato(dados: MandatoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(get_current_user)):
    exigir_quem_registra_mandatos(db, usuario)
    if troca_da_presidencia.e_troca(db, dados):
        return troca_da_presidencia.auditar_o_pedido(db, usuario, troca_da_presidencia.pedir_a_posse(db, usuario, dados), request)
    mandato = dar_posse(db, usuario, dados)
    exigir_quem_registre_com_acesso(db, mandato)
    auditar_posse(db, usuario, mandato, request)  # grava a posse e a linha da Auditoria juntas
    return serializar_mandato(mandato)


@router.get("/api/mandatos/", summary="Listar mandatos")
def listar_mandatos(
    id_associado: Optional[int] = None, orgao_codigo: Optional[str] = None, apenas_vigentes: bool = False,
    db: Session = Depends(get_db), usuario=Depends(get_current_user),
):
    consulta = db.query(Mandato)
    if id_associado is not None:
        consulta = consulta.filter(Mandato.id_associado == id_associado)
    if orgao_codigo:
        consulta = consulta.filter(Mandato.orgao_codigo == orgao_codigo.upper())
    mandatos = consulta.order_by(Mandato.data_inicio.desc()).all()
    if apenas_vigentes:
        mandatos = [m for m in mandatos if m.vigente()]
    registra = pode_registrar_mandatos(db, usuario)
    meus = {i for (i,) in db.query(Associado.id_associado).filter(Associado.id_usuario == usuario.id_usuario)}
    return [serializar_mandato(m, le_a_declaracao=registra or m.id_associado in meus) for m in mandatos]


@router.get("/api/mandatos/vencendo", summary="Mandatos vigentes vencendo dentro de N dias (alerta)")
def alerta_mandatos_vencendo(dias: int = Query(90, ge=1, le=365), db: Session = Depends(get_db), _usuario=Depends(_permissao_governanca)):
    return [
        {**serializar_mandato(item["mandato"]), "dias_restantes": item["dias_restantes"]}
        for item in mandatos_vencendo(db, dias)
    ]


@router.post("/api/mandatos/{id_mandato}/encerrar", summary="Encerrar mandato antecipadamente (vacância); o do Presidente, só com quem assume no mesmo ato")
def encerrar_mandato(id_mandato: int, dados: MandatoEncerrar, request: Request, db: Session = Depends(get_db), usuario=Depends(get_current_user)):
    exigir_quem_registra_mandatos(db, usuario)
    mandato = db.query(Mandato).filter(Mandato.id_mandato == id_mandato).first()
    if not mandato:
        raise HTTPException(status_code=404, detail="Mandato não encontrado.")
    if not mandato.vigente():
        raise HTTPException(status_code=400, detail="Mandato já não está vigente.")
    if dados.quem_assume:
        if (mandato.orgao_codigo, mandato.cargo_codigo) != (ORGAO_DIRETORIA, PRESIDENTE):
            raise HTTPException(status_code=400, detail="Só o encerramento do mandato do Presidente informa quem assume no mesmo ato.")
        troca = troca_da_presidencia.pedir(
            db, usuario, sai=mandato, motivo=dados.motivo, referencia_ato=dados.referencia_ato, id_associado_que_assume=dados.quem_assume.id_associado,
            forma=dados.quem_assume.forma, fim=dados.quem_assume.data_fim_previsto,
        )
        return troca_da_presidencia.auditar_o_pedido(db, usuario, troca, request)
    return encerrar(db, usuario, mandato, dados.motivo, request, dados.referencia_ato)


def encerrar(db: Session, usuario, mandato: Mandato, motivo: str, request: Request, referencia_ato: Optional[str] = None) -> dict:
    """O encerramento que não troca o Presidente. Quem chama já conferiu quem é e entrou na fila dos mandatos."""
    marcar_o_fim(db, mandato, motivo, referencia_ato)
    try:
        if (mandato.orgao_codigo, mandato.cargo_codigo) == (ORGAO_DIRETORIA, PRESIDENTE) and not em_exercicio_na_diretoria(db, PRESIDENTE):
            raise HTTPException(
                status_code=400,
                detail="A Presidência não pode ficar vaga: informe, no mesmo ato, quem assume (o novo Presidente eleito ou um Vice-Presidente, interinamente).",
            )
        if mandato.cargo_codigo in REGISTRADORES and not em_exercicio_na_diretoria(db, *REGISTRADORES):
            raise HTTPException(status_code=400, detail="Registre antes o mandato do Presidente: sem ele, ninguém mais poderia registrar mandatos.")
        exigir_quem_registre_com_acesso(db)
    except Exception:
        db.rollback()
        raise

    registrar_auditoria(  # a linha da Auditoria grava junto o encerramento
        db, usuario, "mandatos", "ENCERRADO", id_registro_afetado=mandato.id_mandato,
        dados_depois={"motivo": motivo, "referencia_ato": referencia_ato}, ip_origem=request.client.host if request.client else None,
    )

    # Art. 26 do estatuto: sem substituto imediato no órgão/cargo, a Assembleia Geral precisa ser
    # convocada extraordinariamente para a recomposição - convocação em si é FASE 2.2 (Assembleia
    # ainda não construída), então aqui só se registra a pendência, nunca convocação automática.
    outros_vigentes = [
        m for m in db.query(Mandato).filter(
            Mandato.orgao_codigo == mandato.orgao_codigo, Mandato.cargo_codigo == mandato.cargo_codigo,
            Mandato.id_mandato != mandato.id_mandato,
        ).all()
        if m.vigente()
    ]
    vaga_aberta = not outros_vigentes
    if vaga_aberta:
        registrar_auditoria(
            db, usuario, "mandatos", "VACANCIA_SEM_SUBSTITUTO", id_registro_afetado=mandato.id_mandato,
            dados_depois={"orgao_codigo": mandato.orgao_codigo, "cargo_codigo": mandato.cargo_codigo},
            ip_origem=request.client.host if request.client else None,
        )

    # v5.7d: a pessoa que ficou sem mandato não pode ficar com a foto guardada (decisão do Presidente): sai na hora (o vencimento natural é apanhado pela rotina periódica)
    foto_apagada = servico_fotos.apagar_foto_se_sem_mandato(
        db, mandato.id_associado, usuario=usuario, ip=request.client.host if request.client else None,
    )

    resposta = serializar_mandato(mandato)
    resposta["vaga_aberta"] = vaga_aberta
    resposta["foto_apagada"] = foto_apagada
    if vaga_aberta:
        resposta["pendencia"] = "Art. 26 do estatuto exige Assembleia Geral Extraordinária para recomposição do órgão - convocação automática ainda não implementada (v2.2)."
    return resposta


@router.post("/api/mandatos/conflitos-interesse", summary="Declarar conflito de interesse")
def declarar_conflito_interesse(dados: DeclaracaoConflitoInteresseCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_governanca)):
    if not db.query(Associado).filter(Associado.id_associado == dados.id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    declaracao = DeclaracaoConflitoInteresse(
        id_associado=dados.id_associado, descricao=dados.descricao, id_fornecedor=dados.id_fornecedor,
        id_usuario_criacao=usuario.id_usuario,
    )
    db.add(declaracao)
    db.commit()
    db.refresh(declaracao)
    registrar_auditoria(
        db, usuario, "declaracoes_conflito_interesse", "CREATE", id_registro_afetado=declaracao.id_declaracao,
        dados_depois={"id_associado": declaracao.id_associado, "descricao": declaracao.descricao, "id_fornecedor": declaracao.id_fornecedor},
        ip_origem=request.client.host if request.client else None,
    )
    return {"mensagem": "Conflito de interesse declarado.", "id_declaracao": declaracao.id_declaracao}


@router.get("/api/mandatos/conflitos-interesse", summary="Listar declarações de conflito de interesse")
def listar_conflitos_interesse(id_associado: Optional[int] = None, apenas_ativas: bool = True, db: Session = Depends(get_db), _usuario=Depends(_permissao_governanca)):
    consulta = db.query(DeclaracaoConflitoInteresse)
    if id_associado is not None:
        consulta = consulta.filter(DeclaracaoConflitoInteresse.id_associado == id_associado)
    if apenas_ativas:
        consulta = consulta.filter(DeclaracaoConflitoInteresse.ativa.is_(True))
    declaracoes = consulta.order_by(DeclaracaoConflitoInteresse.criado_em.desc()).all()
    return [
        {
            "id_declaracao": d.id_declaracao, "id_associado": d.id_associado, "descricao": d.descricao,
            "ativa": d.ativa, "id_fornecedor": d.id_fornecedor, "criado_em": d.criado_em,
        }
        for d in declaracoes
    ]


@router.put("/api/mandatos/conflitos-interesse/{id_declaracao}/encerrar", summary="Encerrar declaração de conflito de interesse")
def encerrar_conflito_interesse(id_declaracao: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_governanca)):
    declaracao = db.query(DeclaracaoConflitoInteresse).filter(DeclaracaoConflitoInteresse.id_declaracao == id_declaracao).first()
    if not declaracao:
        raise HTTPException(status_code=404, detail="Declaração não encontrada.")
    declaracao.ativa = False
    db.commit()
    registrar_auditoria(
        db, usuario, "declaracoes_conflito_interesse", "ENCERRADA", id_registro_afetado=id_declaracao,
        ip_origem=request.client.host if request.client else None,
    )
    return {"mensagem": "Declaração encerrada."}
