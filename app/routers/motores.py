"""v4.0 (FASE 4) - motores compartilhados: presença/check-in, inscrição, documento gerado,
indicadores e agenda/conflito. Gate de permissão único (`exigir_permissao("projetos")`) porque
FASE 4 é o primeiro consumidor real - quando outra fase (ex.: FASE 14, aula) também consumir,
a checagem de permissão de escrita passa a ser decidida por quem chama o motor, nunca solta."""
from typing import Optional

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.eventos import Evento
from app.models.motores import CANCELADO, TemplateDocumento
from app.models.pessoas import Pessoa
from app.schemas.motores import (
    DocumentoEmitir,
    IndicadorCriar,
    InscricaoAlterarStatus,
    InscricaoCriar,
    InscricaoVincularCobranca,
    MedicaoIndicadorCriar,
    RegistrarEntradaCriar,
    TemplateDocumentoCriar,
)
from app.security import exigir_permissao
from app.services import cobranca_evento, documentos, indicadores, inscricao, presenca, vagas
from app.services.eventos import CONTEXTO_EVENTO
from app.services.formato import reais
from app import paginacao

router = APIRouter()
_permissao_projetos = exigir_permissao("projetos")
_permissao_exportar_inscricoes = exigir_permissao("exportar_inscricoes_evento")


def _ip_origem(request: Request) -> str:
    return request.client.host if request.client else None


# ==========================================
# MOTOR DE PRESENÇA/CHECK-IN
# ==========================================
@router.post("/api/presencas/entrada", summary="Registrar entrada (motor de presença/check-in)")
def registrar_entrada_endpoint(dados: RegistrarEntradaCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    registro = presenca.registrar_entrada(
        db, contexto_tipo=dados.contexto_tipo, id_contexto=dados.id_contexto, id_pessoa=dados.id_pessoa,
        meio_registro=dados.meio_registro, id_usuario_operador=usuario.id_usuario,
    )
    registrar_auditoria(
        db, usuario, "registros_presenca", "CREATE", id_registro_afetado=registro.id_registro,
        dados_depois={"contexto_tipo": registro.contexto_tipo, "id_contexto": registro.id_contexto, "id_pessoa": registro.id_pessoa},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Entrada registrada.", "id_registro": registro.id_registro}


@router.post("/api/presencas/{id_registro}/saida", summary="Registrar saída (motor de presença/check-in)")
def registrar_saida_endpoint(id_registro: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    registro = presenca.registrar_saida(db, id_registro=id_registro, id_usuario_operador=usuario.id_usuario)
    registrar_auditoria(db, usuario, "registros_presenca", "SAIDA", id_registro_afetado=registro.id_registro, ip_origem=_ip_origem(request))
    return {"mensagem": "Saída registrada."}


@router.get("/api/presencas/", summary="Listar presenças de um contexto")
def listar_presencas_endpoint(contexto_tipo: str, id_contexto: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos)):
    return [
        {
            "id_registro": r.id_registro, "id_pessoa": r.id_pessoa, "hora_entrada": r.hora_entrada,
            "hora_saida": r.hora_saida, "meio_registro": r.meio_registro,
        }
        for r in presenca.listar_presencas(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto)
    ]


# ==========================================
# MOTOR DE INSCRIÇÃO
# ==========================================
@router.post("/api/inscricoes/", summary="Inscrever pessoa em um contexto (motor de inscrição)")
def inscrever_endpoint(dados: InscricaoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    inscricao_criada = inscricao.inscrever(
        db, contexto_tipo=dados.contexto_tipo, id_contexto=dados.id_contexto, id_pessoa=dados.id_pessoa,
        respostas_formulario=dados.respostas_formulario, id_usuario_operador=usuario.id_usuario,
    )
    registrar_auditoria(
        db, usuario, "inscricoes", "CREATE", id_registro_afetado=inscricao_criada.id_inscricao,
        dados_depois={"contexto_tipo": inscricao_criada.contexto_tipo, "id_contexto": inscricao_criada.id_contexto, "id_pessoa": inscricao_criada.id_pessoa},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Inscrição registrada.", "id_inscricao": inscricao_criada.id_inscricao, "status": inscricao_criada.status}


@router.put("/api/inscricoes/{id_inscricao}/status", summary="Alterar status de uma inscrição")
def alterar_status_inscricao_endpoint(id_inscricao: int, dados: InscricaoAlterarStatus, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    inscricao_atualizada, devolucao, acordo_com_outras_dividas, id_devolucao_desfeita = vagas.alterar_status_com_controle_de_vaga(
        db, id_inscricao=id_inscricao, novo_status=dados.status, pela_asaf=dados.pela_asaf, id_usuario=usuario.id_usuario,
    )
    # pagou e, pela regra do prazo, não tem nada a receber de volta: quem cancelou precisa saber
    pago = cobranca_evento.valor_pago_sem_devolucao(db, inscricao_atualizada) if inscricao_atualizada.status == CANCELADO else 0
    registrar_auditoria(
        db, usuario, "inscricoes", "UPDATE", id_registro_afetado=inscricao_atualizada.id_inscricao,
        dados_depois={
            "status": inscricao_atualizada.status, **cobranca_evento.cobranca_para_auditoria(db, inscricao_atualizada),
            **({"valor_pago_sem_devolucao": str(pago)} if pago > 0 else {}),
            **({"id_titulo_reembolso": devolucao.id_titulo, "valor_do_reembolso": str(devolucao.valor_original)} if devolucao else {}),
            **({"pela_asaf": True, "motivo": dados.motivo} if dados.pela_asaf else {}),
            **({"id_titulo_reembolso_cancelado": id_devolucao_desfeita} if id_devolucao_desfeita else {}),
        },
        ip_origem=_ip_origem(request),
    )
    aviso = None
    if devolucao is not None:
        aviso = f"Devolução de {reais(devolucao.valor_original)} pedida: o Financeiro foi avisado e confirma ao registrar o pagamento. Quem pediu não registra: tem de ser outra pessoa."
    elif acordo_com_outras_dividas:
        aviso = "A cobrança desta inscrição foi negociada junto com outras dívidas: as parcelas do acordo continuam, e nenhuma devolução foi pedida. Trate com a tesouraria."
    elif pago > 0:
        aviso = f"Esta pessoa já pagou {reais(pago)} pela inscrição. Pela regra do prazo de cancelamento deste evento, não há devolução."
    return {"mensagem": "Status atualizado.", "status": inscricao_atualizada.status, "aviso": aviso}


@router.put("/api/inscricoes/{id_inscricao}/cobranca", summary="Vincular inscrição a um título de cobrança")
def vincular_cobranca_endpoint(id_inscricao: int, dados: InscricaoVincularCobranca, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    inscricao_atualizada = inscricao.vincular_cobranca(db, id_inscricao=id_inscricao, id_titulo=dados.id_titulo)
    registrar_auditoria(
        db, usuario, "inscricoes", "VINCULAR_COBRANCA", id_registro_afetado=inscricao_atualizada.id_inscricao,
        dados_depois={"id_titulo_cobranca": inscricao_atualizada.id_titulo_cobranca}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Cobrança vinculada."}


@router.get("/api/inscricoes/", summary="Listar inscrições de um contexto")
def listar_inscricoes_endpoint(
    contexto_tipo: str, id_contexto: int, busca: str = None, status: str = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos),
):
    inscritos = inscricao.listar_inscricoes(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, busca=busca, status=status)
    nomes = inscricao.mapear_nomes_pessoas(db, [i.id_pessoa for i in inscritos])
    return [
        {
            "id_inscricao": i.id_inscricao, "id_pessoa": i.id_pessoa, "nome_pessoa": nomes.get(i.id_pessoa),
            "status": i.status, "id_titulo_cobranca": i.id_titulo_cobranca, "data_inscricao": i.data_inscricao,
            # Ponto de Revisão FASE 7 (1/3): a versão do aviso que a pessoa aceitou ao se inscrever pelo site (a 1 era um consentimento)
            "consentimento_lgpd_versao": i.consentimento_lgpd_versao,
        }
        for i in inscritos
    ]


@router.get("/api/inscricoes/exportar", summary="Exportar inscrições de um contexto (v4.10 - permissão própria, nunca casual)")
def exportar_inscricoes_endpoint(
    contexto_tipo: str, id_contexto: int, request: Request, db: Session = Depends(get_db),
    usuario=Depends(_permissao_exportar_inscricoes),
):
    inscritos = inscricao.listar_inscricoes(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto)
    nomes = inscricao.mapear_nomes_pessoas(db, [i.id_pessoa for i in inscritos])
    registrar_auditoria(
        db, usuario, "inscricoes", "EXPORTAR", dados_depois={"contexto_tipo": contexto_tipo, "id_contexto": id_contexto, "quantidade": len(inscritos)},
        ip_origem=_ip_origem(request),
    )
    return [
        {
            "id_inscricao": i.id_inscricao, "nome_pessoa": nomes.get(i.id_pessoa), "status": i.status,
            "data_inscricao": i.data_inscricao,
        }
        for i in inscritos
    ]


# ==========================================
# MOTOR DE DOCUMENTO GERADO
# ==========================================
@router.post("/api/templates-documento/", summary="Cadastrar Template de Documento")
def criar_template_endpoint(dados: TemplateDocumentoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    template = documentos.criar_template(db, codigo=dados.codigo, nome=dados.nome, corpo_texto=dados.corpo_texto)
    registrar_auditoria(
        db, usuario, "templates_documento", "CREATE", id_registro_afetado=template.id_template,
        dados_depois={"codigo": template.codigo, "nome": template.nome}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Template cadastrado.", "id_template": template.id_template}


@router.get("/api/templates-documento/", summary="Listar Templates de Documento")
def listar_templates_endpoint(db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos)):
    return [
        {"id_template": t.id_template, "codigo": t.codigo, "nome": t.nome, "ativo": t.ativo}
        for t in documentos.listar_templates(db)
    ]


@router.post("/api/documentos-emitidos/", summary="Emitir documento a partir de um template (motor de documento gerado)")
def emitir_documento_endpoint(dados: DocumentoEmitir, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    documento = documentos.emitir_documento(
        db, codigo_template=dados.codigo_template, variaveis=dados.variaveis, contexto_tipo=dados.contexto_tipo,
        id_contexto=dados.id_contexto, id_pessoa=dados.id_pessoa, id_usuario=usuario.id_usuario,
    )
    registrar_auditoria(
        db, usuario, "documentos_emitidos", "CREATE", id_registro_afetado=documento.id_documento,
        dados_depois={"numero_sequencial": documento.numero_sequencial, "id_template": documento.id_template},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Documento emitido.", "id_documento": documento.id_documento, "numero_sequencial": documento.numero_sequencial, "caminho_arquivo": documento.caminho_arquivo}


@router.get("/api/documentos-emitidos/", summary="Listar Documentos Emitidos")
def listar_documentos_emitidos_endpoint(
    resposta: Response, contexto_tipo: str = None, id_contexto: int = None, id_pessoa: int = None,
    pagina: Optional[int] = paginacao.PAGINA, por_pagina: int = paginacao.POR_PAGINA,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos),
):
    # v9.2c: com `pagina`, só aquela página (o total no cabeçalho X-Total-Count; app/paginacao.py)
    emitidos = paginacao.aplicar(
        documentos.consulta_documentos_emitidos(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, id_pessoa=id_pessoa), pagina, por_pagina, resposta,
    )
    # a lista é para gente ler: o nome do modelo (Certificado, Crachá), de quem recebeu e do evento, não só números
    modelos = {t.id_template: t.nome for t in db.query(TemplateDocumento).all()}
    ids_pessoas = {d.id_pessoa for d in emitidos if d.id_pessoa is not None}
    pessoas = {p.id_pessoa: p.nome_completo for p in db.query(Pessoa).filter(Pessoa.id_pessoa.in_(ids_pessoas)).all()} if ids_pessoas else {}
    ids_eventos = {d.id_contexto for d in emitidos if d.contexto_tipo == CONTEXTO_EVENTO and d.id_contexto is not None}
    eventos = {e.id_evento: e.titulo for e in db.query(Evento).filter(Evento.id_evento.in_(ids_eventos)).all()} if ids_eventos else {}
    return [
        {
            "id_documento": d.id_documento, "id_template": d.id_template, "nome_template": modelos.get(d.id_template),
            "numero_sequencial": d.numero_sequencial, "contexto_tipo": d.contexto_tipo, "id_contexto": d.id_contexto,
            "titulo_contexto": eventos.get(d.id_contexto) if d.contexto_tipo == CONTEXTO_EVENTO else None,
            "id_pessoa": d.id_pessoa, "nome_pessoa": pessoas.get(d.id_pessoa),
            "caminho_arquivo": d.caminho_arquivo, "emitida_em": d.emitida_em,
        }
        for d in emitidos
    ]


# ==========================================
# MOTOR DE INDICADORES
# ==========================================
@router.post("/api/indicadores/", summary="Cadastrar Indicador")
def criar_indicador_endpoint(dados: IndicadorCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    indicador = indicadores.criar_indicador(
        db, nome=dados.nome, unidade=dados.unidade, meta=dados.meta, periodicidade=dados.periodicidade,
        contexto_tipo=dados.contexto_tipo, id_contexto=dados.id_contexto,
    )
    registrar_auditoria(
        db, usuario, "indicadores", "CREATE", id_registro_afetado=indicador.id_indicador,
        dados_depois={"nome": indicador.nome, "unidade": indicador.unidade}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Indicador cadastrado.", "id_indicador": indicador.id_indicador}


@router.get("/api/indicadores/", summary="Listar Indicadores")
def listar_indicadores_endpoint(contexto_tipo: str = None, id_contexto: int = None, db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos)):
    return [
        {
            "id_indicador": i.id_indicador, "nome": i.nome, "unidade": i.unidade, "meta": i.meta,
            "periodicidade": i.periodicidade, "contexto_tipo": i.contexto_tipo, "id_contexto": i.id_contexto,
        }
        for i in indicadores.listar_indicadores(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto)
    ]


@router.post("/api/indicadores/{id_indicador}/medicoes", summary="Registrar Medição de Indicador")
def registrar_medicao_endpoint(id_indicador: int, dados: MedicaoIndicadorCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_projetos)):
    medicao = indicadores.registrar_medicao(db, id_indicador=id_indicador, valor=dados.valor, periodo=dados.periodo, fonte=dados.fonte, id_usuario=usuario.id_usuario)
    registrar_auditoria(
        db, usuario, "medicoes_indicador", "CREATE", id_registro_afetado=medicao.id_medicao,
        dados_depois={"id_indicador": medicao.id_indicador, "periodo": medicao.periodo, "valor": str(medicao.valor)},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Medição registrada.", "id_medicao": medicao.id_medicao}


@router.get("/api/indicadores/{id_indicador}/medicoes", summary="Listar Medições de um Indicador")
def listar_medicoes_endpoint(id_indicador: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_projetos)):
    return [
        {"id_medicao": m.id_medicao, "valor": m.valor, "periodo": m.periodo, "fonte": m.fonte, "medido_em": m.medido_em}
        for m in indicadores.listar_medicoes(db, id_indicador=id_indicador)
    ]
