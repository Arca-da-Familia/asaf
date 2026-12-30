"""v2.1 (FASE 2) - Diretoria, Conselho Fiscal e mandatos: quem ocupa qual cargo, vacância e
declaração de conflito de interesse. Registrar e encerrar mandato é do CARGO (v9.6t: o Presidente e o 1º
Secretário em exercício, ver `app/services/mandatos.py::pode_registrar_mandatos`); a foto e o conflito de
interesse, da permissão `governanca`; leitura liberada a qualquer usuário autenticado."""
import calendar
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.services.consentimentos import ApagarFotoDaDiretoria
from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo
from app.models.mandatos import DeclaracaoConflitoInteresse, Mandato
from app.schemas.mandatos import DeclaracaoConflitoInteresseCriar, MandatoCriar, MandatoEncerrar, QuemAssumeAPresidencia
from app.security import exigir_permissao, get_current_user
from app.services import fotos_da_diretoria as servico_fotos
from app.services.estatuto import obter_regra_vigente
from app.services.fuso import dia_em_belem, hoje_em_belem
from app.services.mandatos import (
    ORGAO_DIRETORIA,
    PRESIDENTE,
    REGISTRADORES,
    VICE_PRESIDENTES,
    e_a_propria_pessoa,
    em_exercicio_na_diretoria,
    esperar_a_vez_nos_mandatos,
    mandatos_que_ocupam_a_vaga,
    mandatos_vencendo,
    mandatos_vigentes_do_associado,
    pode_registrar_mandatos,
    so_registra_quem_nao_tem_acesso,
    sucessao_no_mesmo_dia,
    vagas_do_cargo,
)

router = APIRouter()
_permissao_governanca = exigir_permissao("governanca")


def _validar_codigo_catalogo(db: Session, chave_catalogo: str, codigo: str) -> None:
    catalogo = db.query(Catalogo).filter(Catalogo.chave == chave_catalogo).first()
    opcao = (
        db.query(OpcaoCatalogo).filter(
            OpcaoCatalogo.id_catalogo == catalogo.id_catalogo if catalogo else -1,
            OpcaoCatalogo.codigo == codigo, OpcaoCatalogo.ativo.is_(True),
        ).first()
        if catalogo else None
    )
    if not opcao:
        raise HTTPException(status_code=400, detail=f"Código '{codigo}' não existe (ou está inativo) no catálogo '{chave_catalogo}'.")


def _serializar_mandato(m: Mandato) -> dict:
    return {
        "id_mandato": m.id_mandato, "id_associado": m.id_associado, "orgao_codigo": m.orgao_codigo,
        "cargo_codigo": m.cargo_codigo, "data_inicio": m.data_inicio, "data_fim_previsto": m.data_fim_previsto,
        "data_fim_efetivo": m.data_fim_efetivo, "motivo_encerramento": m.motivo_encerramento,
        "ato_origem": m.ato_origem, "vigente": m.vigente(),
    }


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


RECUSA_DE_QUEM_NAO_REGISTRA = (
    "Só o Presidente ou o 1º Secretário em exercício registra ou encerra mandatos (o 2º Secretário, quando não há 1º Secretário em exercício)."
)
RECUSA_DO_PROPRIO_MANDATO = (
    "Ninguém registra o próprio mandato: o Presidente registra o do 1º Secretário, e o 1º Secretário registra o do Presidente."
)


def exigir_quem_registra_mandatos(db: Session, usuario) -> None:
    """v9.6t - entra na fila dos mandatos e SÓ ENTÃO confere quem é (o cargo de quem espera pode ter acabado de se encerrar). Vem antes de se procurar
    o mandato ou o associado: a recusa é igual para o que existe e o que não existe."""
    esperar_a_vez_nos_mandatos(db)
    if not pode_registrar_mandatos(db, usuario):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_NAO_REGISTRA)


def dar_posse(db: Session, usuario, dados: MandatoCriar) -> Mandato:
    """Registra o mandato SEM gravar em definitivo: quem chama já passou por `exigir_quem_registra_mandatos` e grava tudo de uma vez."""
    if not db.query(Associado).filter(Associado.id_associado == dados.id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if e_a_propria_pessoa(db, usuario, dados.id_associado):
        raise HTTPException(status_code=403, detail=RECUSA_DO_PROPRIO_MANDATO)
    _validar_codigo_catalogo(db, "orgao_direcao", dados.orgao_codigo)
    _validar_codigo_catalogo(db, "titulo_cargo", dados.cargo_codigo)

    data_inicio = datetime.combine(dados.data_inicio, datetime.min.time())
    if dados.data_fim_previsto:
        data_fim_previsto = datetime.combine(dados.data_fim_previsto, datetime.min.time())
    else:
        anos = int(obter_regra_vigente(db, "DURACAO_MANDATO_ANOS", "4") or "4")
        ano_fim = data_inicio.year + anos
        # posse em 29/02 e fim num ano que não é bissexto: termina em 28/02 (antes dava erro 500)
        dia_fim = 28 if data_inicio.month == 2 and data_inicio.day == 29 and not calendar.isleap(ano_fim) else data_inicio.day
        data_fim_previsto = datetime(ano_fim, data_inicio.month, dia_fim)
    if data_fim_previsto <= data_inicio:
        raise HTTPException(status_code=400, detail="Data de fim previsto deve ser depois do início.")

    # Um titular por cargo (Art. 19) e três conselheiros fiscais (Art. 24): sem isso, dois Presidentes somavam as permissões do cargo.
    ocupantes = mandatos_que_ocupam_a_vaga(db, dados.orgao_codigo, dados.cargo_codigo, data_inicio.date(), data_fim_previsto.date())
    vagas = vagas_do_cargo(db, dados.orgao_codigo, dados.cargo_codigo)
    saem, entram = sucessao_no_mesmo_dia(ocupantes, dados.id_associado, data_inicio.date(), data_fim_previsto.date(), vagas)
    ocupantes = [m for m in ocupantes if m not in saem and m not in entram]
    if any(m.id_associado == dados.id_associado for m in ocupantes):
        raise HTTPException(status_code=409, detail="Este associado já tem mandato neste cargo no período.")
    if len(ocupantes) >= vagas:
        raise HTTPException(
            status_code=409,
            detail=(
                f"O cargo já está ocupado no período ({len(ocupantes)} de {vagas} vaga(s)): encerre o mandato atual "
                "(renúncia, destituição ou impedimento) antes de dar posse a outra pessoa."
                + (" Na Presidência, quem assume é informado no próprio encerramento." if dados.cargo_codigo == PRESIDENTE else "")
            ),
        )

    mandato = Mandato(
        id_associado=dados.id_associado, orgao_codigo=dados.orgao_codigo, cargo_codigo=dados.cargo_codigo,
        data_inicio=data_inicio, data_fim_previsto=data_fim_previsto, ato_origem=dados.ato_origem,
        id_usuario_criacao=usuario.id_usuario,
    )
    db.add(mandato)
    # quem sai deixa de valer no instante em que o novo começa: à meia-noite do dia da posse ou, se ela é registrada no próprio dia, agora
    for sai in saem:
        sai.data_fim_efetivo = datetime.utcnow() if dados.data_inicio == hoje_em_belem() else mandato.comeca_em
    if entram:
        mandato.data_fim_efetivo = entram[0].comeca_em
    db.flush()
    return mandato


def exigir_quem_registre_com_acesso(db: Session, *novos: Mandato) -> None:
    """Depois da posse ou do encerramento, e ANTES de gravar em definitivo: alguém que registra mandatos precisa conseguir entrar no sistema, agora e
    no dia em que começar o mandato novo de um cargo que registra. Senão, desfaz tudo e diz o que fazer antes."""
    agora = datetime.utcnow()
    comecos = {max(agora, m.comeca_em) for m in novos if m.orgao_codigo == ORGAO_DIRETORIA and m.cargo_codigo in REGISTRADORES}
    for momento in sorted({agora, *comecos}):
        if so_registra_quem_nao_tem_acesso(db, momento):
            db.rollback()
            raise HTTPException(status_code=400, detail=(
                f"Nada foi gravado: a partir de {dia_em_belem(momento)}, só registraria mandatos quem não tem acesso ao sistema (sem conta ou com a conta "
                "desativada), e ninguém mais poderia registrar. Antes, em Associados, use \"Conceder acesso\" (sem conta) ou \"Readmitir associado\" (desligado)."
            ))


def auditar_posse(db: Session, usuario, mandato: Mandato, request: Request, **mais) -> None:
    # v2.1 - "toda concessão/revogação vai para AuditLog": a concessão automática de permissão
    # pelo cargo (ver app.security.usuario_tem_permissao) é computada na leitura, sem evento
    # discreto no vencimento natural - o que É auditável e registrado aqui é a decisão humana que
    # criou o mandato (e, portanto, concedeu a permissão do cargo a partir de agora).
    terminam = [i for (i,) in db.query(Mandato.id_mandato).filter(
        Mandato.orgao_codigo == mandato.orgao_codigo, Mandato.cargo_codigo == mandato.cargo_codigo, Mandato.data_fim_previsto == mandato.data_inicio,
        Mandato.data_fim_efetivo.isnot(None), Mandato.motivo_encerramento.is_(None),
    ).order_by(Mandato.id_mandato).all()]
    if terminam:
        mais["mandatos_que_terminam_com_a_posse"] = terminam
    registrar_auditoria(
        db, usuario, "mandatos", "CREATE", id_registro_afetado=mandato.id_mandato,
        dados_depois={"id_associado": mandato.id_associado, "cargo_codigo": mandato.cargo_codigo, "orgao_codigo": mandato.orgao_codigo, **mais},
        ip_origem=request.client.host if request.client else None,
    )


@router.post("/api/mandatos/", summary="Criar mandato (posse em cargo/órgão)")
def criar_mandato(dados: MandatoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(get_current_user)):
    exigir_quem_registra_mandatos(db, usuario)
    mandato = dar_posse(db, usuario, dados)
    exigir_quem_registre_com_acesso(db, mandato)
    auditar_posse(db, usuario, mandato, request)  # grava a posse e a linha da Auditoria juntas
    return _serializar_mandato(mandato)


@router.get("/api/mandatos/", summary="Listar mandatos")
def listar_mandatos(
    id_associado: Optional[int] = None, orgao_codigo: Optional[str] = None, apenas_vigentes: bool = False,
    db: Session = Depends(get_db), _usuario=Depends(get_current_user),
):
    consulta = db.query(Mandato)
    if id_associado is not None:
        consulta = consulta.filter(Mandato.id_associado == id_associado)
    if orgao_codigo:
        consulta = consulta.filter(Mandato.orgao_codigo == orgao_codigo.upper())
    mandatos = consulta.order_by(Mandato.data_inicio.desc()).all()
    if apenas_vigentes:
        mandatos = [m for m in mandatos if m.vigente()]
    return [_serializar_mandato(m) for m in mandatos]


@router.get("/api/mandatos/vencendo", summary="Mandatos vigentes vencendo dentro de N dias (alerta)")
def alerta_mandatos_vencendo(dias: int = Query(90, ge=1, le=365), db: Session = Depends(get_db), _usuario=Depends(_permissao_governanca)):
    return [
        {**_serializar_mandato(item["mandato"]), "dias_restantes": item["dias_restantes"]}
        for item in mandatos_vencendo(db, dias)
    ]


def _dar_posse_a_quem_assume(db: Session, usuario, sai: Mandato, quem: QuemAssumeAPresidencia, referencia_ato: Optional[str]) -> Mandato:
    """Decisão do Presidente (25/11/2026): a Presidência nunca fica vaga. Quem assume é o novo eleito ou um Vice-Presidente em exercício, interino
    (Estatuto, art. 21, parágrafo único), e a posse entra na MESMA transação do encerramento."""
    if quem.id_associado == sai.id_associado:
        raise HTTPException(status_code=400, detail="Quem deixa a Presidência não pode ser quem assume no mesmo ato.")
    ato, inicio, fim = referencia_ato, hoje_em_belem(sai.data_fim_efetivo), quem.data_fim_previsto
    if quem.forma == "INTERINO":
        if not any(m.id_associado == quem.id_associado for m in em_exercicio_na_diretoria(db, *VICE_PRESIDENTES)):
            raise HTTPException(status_code=400, detail="Só o 1º ou o 2º Vice-Presidente em exercício assume a Presidência interinamente (Estatuto, art. 21).")
        ato = "Interino (Estatuto, art. 21, parágrafo único)" + (f" - {referencia_ato}" if referencia_ato else "")
        if fim is None:  # até o fim do mandato de quem saiu, ou até a posse do Presidente já registrado para o período seguinte
            proximo = db.query(func.min(Mandato.data_inicio)).filter(
                Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo == PRESIDENTE, Mandato.data_inicio > datetime.combine(inicio, datetime.min.time()),
                or_(Mandato.data_fim_efetivo.is_(None), Mandato.data_fim_efetivo > Mandato.data_inicio),
            ).scalar()
            fim = min(filter(None, (sai.data_fim_previsto, proximo))).date()
            if fim <= inicio:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "O mandato do Presidente termina hoje, então o interino não teria prazo: informe o fim do mandato de quem assume, "
                        "ou registre o novo Presidente eleito."
                    ),
                )
    return dar_posse(db, usuario, MandatoCriar(
        id_associado=quem.id_associado, orgao_codigo=ORGAO_DIRETORIA, cargo_codigo=PRESIDENTE, data_inicio=inicio, data_fim_previsto=fim, ato_origem=ato,
    ))


@router.post("/api/mandatos/{id_mandato}/encerrar", summary="Encerrar mandato antecipadamente (vacância); o do Presidente, só com quem assume no mesmo ato")
def encerrar_mandato(id_mandato: int, dados: MandatoEncerrar, request: Request, db: Session = Depends(get_db), usuario=Depends(get_current_user)):
    exigir_quem_registra_mandatos(db, usuario)
    mandato = db.query(Mandato).filter(Mandato.id_mandato == id_mandato).first()
    if not mandato:
        raise HTTPException(status_code=404, detail="Mandato não encontrado.")
    if not mandato.vigente():
        raise HTTPException(status_code=400, detail="Mandato já não está vigente.")
    da_presidencia = (mandato.orgao_codigo, mandato.cargo_codigo) == (ORGAO_DIRETORIA, PRESIDENTE)
    if dados.quem_assume and not da_presidencia:
        raise HTTPException(status_code=400, detail="Só o encerramento do mandato do Presidente informa quem assume no mesmo ato.")

    mandato.data_fim_efetivo = datetime.utcnow()
    mandato.motivo_encerramento = dados.motivo
    if dados.referencia_ato:
        mandato.ato_origem = dados.referencia_ato
    db.flush()  # ainda sem gravar em definitivo: qualquer recusa daqui para a frente desfaz o encerramento
    try:
        quem_assumiu = _dar_posse_a_quem_assume(db, usuario, mandato, dados.quem_assume, dados.referencia_ato) if dados.quem_assume else None
        if da_presidencia and not em_exercicio_na_diretoria(db, PRESIDENTE):
            raise HTTPException(
                status_code=400,
                detail="A Presidência não pode ficar vaga: informe, no mesmo ato, quem assume (o novo Presidente eleito ou um Vice-Presidente, interinamente).",
            )
        if mandato.cargo_codigo in REGISTRADORES and not em_exercicio_na_diretoria(db, *REGISTRADORES):
            raise HTTPException(status_code=400, detail="Registre antes o mandato do Presidente: sem ele, ninguém mais poderia registrar mandatos.")
        exigir_quem_registre_com_acesso(db, *([quem_assumiu] if quem_assumiu else []))
    except Exception:
        db.rollback()
        raise

    # a primeira linha da Auditoria grava junto o encerramento e a posse de quem assumiu
    registrar_auditoria(
        db, usuario, "mandatos", "ENCERRADO", id_registro_afetado=mandato.id_mandato,
        dados_depois={
            "motivo": dados.motivo, "referencia_ato": dados.referencia_ato,
            **({"id_mandato_de_quem_assumiu": quem_assumiu.id_mandato} if quem_assumiu else {}),
        },
        ip_origem=request.client.host if request.client else None,
    )
    if quem_assumiu:
        auditar_posse(db, usuario, quem_assumiu, request, forma=dados.quem_assume.forma, no_lugar_do_mandato=mandato.id_mandato)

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

    resposta = _serializar_mandato(mandato)
    resposta["vaga_aberta"] = vaga_aberta
    resposta["foto_apagada"] = foto_apagada
    if quem_assumiu:
        resposta["quem_assumiu"] = _serializar_mandato(quem_assumiu)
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
