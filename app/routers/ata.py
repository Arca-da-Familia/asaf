"""v2.5 (FASE 2) - ata, deliberações e efeitos. Ata nunca é editada depois de assinada - a única
correção possível é uma ata de retificação nova (`POST /api/atas/{id}/retificar`), vinculada à
original. Escreve quem tem `governanca` e o 2º Secretário no lugar do 1º (`_quem_faz_a_ata`); leitura
liberada a qualquer usuário autenticado."""
import os
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.ata import APROVACAO_CONTAS, ASSINADA, CONCLUIDA, ELEICAO, PENDENTE, RASCUNHO, REVOGADA, Ata, CertidaoDeliberacao, Deliberacao
from app.models.governanca import Assembleia
from app.routers import troca_da_presidencia
from app.schemas.ata import AtaRelatoSecretariaAtualizar, AtaRetificar, DeliberacaoConcluir, DeliberacaoCriar, DeliberacaoRevogar
from app.security import exigir_permissao, get_current_user, usuario_tem_permissao
from app.services import documentos_institucionais
from app.services.ata import aplicar_efeitos_deliberacao, gerar_corpo_ata, proximo_numero_ata, proximo_numero_certidao
from app.services.conselho_fiscal import parecer_existe_para_ano
from app.services.mandatos import e_a_propria_pessoa, redige_atas_no_lugar_do_1o
from app.services.posse import RECUSA_DO_PROPRIO_MANDATO, auditar_posse, dar_posse, exigir_quem_registra_mandatos, exigir_quem_registre_com_acesso

router = APIRouter()


def _quem_faz_a_ata(usuario=Depends(get_current_user), db: Session = Depends(get_db)):
    if not usuario_tem_permissao(db, usuario, "governanca") and not redige_atas_no_lugar_do_1o(db, usuario):
        raise HTTPException(status_code=403, detail="Sem permissão 'governanca'.")
    return usuario

EXTENSOES_DOCUMENTO_PERMITIDAS = {".pdf", ".jpg", ".jpeg", ".png"}
TAMANHO_MAXIMO_DOCUMENTO = 15 * 1024 * 1024


_CAMINHO_DO_ORIGINAL = re.compile(r"^/api/documentos/(\d+)/original$")


def _serializar_ata(ata: Ata) -> dict:
    caminho = _CAMINHO_DO_ORIGINAL.match(ata.arquivo_documento_assinado or "")
    return {
        # v5.4a - o documento assinado é um ORIGINAL PRIVADO do módulo Documentos (tem RG/CPF): o painel o baixa
        # por `/api/documentos/<id>/original`, com login e permissão, nunca por link público.
        "id_documento_assinado": int(caminho.group(1)) if caminho else None,
        "id_ata": ata.id_ata, "id_assembleia": ata.id_assembleia, "numero_sequencial": ata.numero_sequencial,
        "corpo_texto": ata.corpo_texto, "relato_secretaria": ata.relato_secretaria, "status": ata.status,
        "assinada_em": ata.assinada_em, "id_ata_retificada": ata.id_ata_retificada, "motivo_retificacao": ata.motivo_retificacao,
        "arquivo_documento_assinado": ata.arquivo_documento_assinado,
        "numero_protocolo_cartorio": ata.numero_protocolo_cartorio, "data_protocolo_cartorio": ata.data_protocolo_cartorio,
    }


@router.get("/api/atas/", summary="Listar todas as atas (com dados da assembleia de origem)")
def listar_atas(db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    atas = db.query(Ata).order_by(Ata.criado_em.desc()).all()
    resultado = []
    for ata in atas:
        assembleia = db.query(Assembleia).filter(Assembleia.id_assembleia == ata.id_assembleia).first()
        linha = _serializar_ata(ata)
        linha["assembleia_tipo"] = assembleia.tipo if assembleia else None
        linha["assembleia_pauta"] = assembleia.pauta if assembleia else None
        resultado.append(linha)
    return resultado


@router.post("/api/assembleias/{id_assembleia}/ata", summary="Gerar rascunho de ata a partir do registro da sessão")
def gerar_ata(id_assembleia: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    assembleia = db.query(Assembleia).filter(Assembleia.id_assembleia == id_assembleia).first()
    if not assembleia:
        raise HTTPException(status_code=404, detail="Assembleia não encontrada.")
    existente = db.query(Ata).filter(Ata.id_assembleia == id_assembleia).first()
    if existente:
        if existente.status == RASCUNHO:
            raise HTTPException(status_code=400, detail="Esta assembleia já tem ata em rascunho - use \"Atualizar o texto\" para refazer o corpo com os dados da sessão.")
        raise HTTPException(status_code=400, detail="Esta assembleia já tem ata - corrija por retificação, não crie outra.")

    ata = Ata(id_assembleia=id_assembleia, corpo_texto=gerar_corpo_ata(db, assembleia), id_usuario_criacao=usuario.id_usuario)
    db.add(ata)
    db.commit()
    db.refresh(ata)
    registrar_auditoria(db, usuario, "atas", "CREATE", id_registro_afetado=ata.id_ata, ip_origem=request.client.host if request.client else None)
    return _serializar_ata(ata)


@router.get("/api/assembleias/{id_assembleia}/ata", summary="Detalhar a ata de uma assembleia")
def obter_ata_da_assembleia(id_assembleia: int, db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    # a mais recente: depois de uma retificação são duas atas na mesma assembleia, e antes não havia ordem (a tela mostrava uma ao acaso)
    ata = db.query(Ata).filter(Ata.id_assembleia == id_assembleia).order_by(Ata.id_ata.desc()).first()
    if not ata:
        raise HTTPException(status_code=404, detail="Esta assembleia ainda não tem ata gerada.")
    return _serializar_ata(ata)


def _buscar_ata_ou_404(db: Session, id_ata: int) -> Ata:
    ata = db.query(Ata).filter(Ata.id_ata == id_ata).first()
    if not ata:
        raise HTTPException(status_code=404, detail="Ata não encontrada.")
    return ata


@router.get("/api/atas/{id_ata}", summary="Detalhar ata")
def detalhar_ata(id_ata: int, db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    return _serializar_ata(_buscar_ata_ou_404(db, id_ata))


@router.post("/api/atas/{id_ata}/regerar-corpo", summary="Refazer o corpo da ata em RASCUNHO com os dados atuais da sessão (presença corrigida depois, por exemplo)")
def regerar_corpo_da_ata(id_ata: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    ata = _buscar_ata_ou_404(db, id_ata)
    if ata.status != RASCUNHO:
        raise HTTPException(status_code=400, detail="Ata já travada não muda de texto - corrija por retificação.")
    if ata.id_ata_retificada:
        raise HTTPException(status_code=400, detail="O texto de uma retificação é o da ata original - explique a correção no relato da secretaria.")
    assembleia = db.query(Assembleia).filter(Assembleia.id_assembleia == ata.id_assembleia).first()
    ata.corpo_texto = gerar_corpo_ata(db, assembleia)
    db.commit()
    db.refresh(ata)
    registrar_auditoria(db, usuario, "atas", "CORPO_REGERADO", id_registro_afetado=ata.id_ata, ip_origem=request.client.host if request.client else None)
    return _serializar_ata(ata)


@router.put("/api/atas/{id_ata}/relato-secretaria", summary="Atualizar o relato da secretaria (único texto livre da ata, só antes de assinar)")
def atualizar_relato_secretaria(id_ata: int, dados: AtaRelatoSecretariaAtualizar, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    ata = _buscar_ata_ou_404(db, id_ata)
    if ata.status != RASCUNHO:
        raise HTTPException(status_code=400, detail=f"Ata está '{ata.status}' - o relato só pode ser alterado enquanto a ata está em rascunho (depois de assinada, ata nunca é editada).")
    ata.relato_secretaria = dados.relato_secretaria
    db.commit()
    db.refresh(ata)
    registrar_auditoria(db, usuario, "atas", "RELATO_SECRETARIA_ATUALIZADO", id_registro_afetado=ata.id_ata, ip_origem=request.client.host if request.client else None)
    return _serializar_ata(ata)


@router.post("/api/atas/{id_ata}/assinar", summary="Assinar a ata (imutável a partir daqui)")
def assinar_ata(id_ata: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    ata = _buscar_ata_ou_404(db, id_ata)
    if ata.status != RASCUNHO:
        raise HTTPException(status_code=400, detail=f"Ata está '{ata.status}', só se assina a partir de '{RASCUNHO}'.")
    ata.status = ASSINADA
    ata.numero_sequencial = proximo_numero_ata(db)
    ata.assinada_em = datetime.utcnow()
    ata.id_usuario_assinatura = usuario.id_usuario
    db.commit()
    registrar_auditoria(db, usuario, "atas", "ASSINADA", id_registro_afetado=ata.id_ata, dados_depois={"numero_sequencial": ata.numero_sequencial}, ip_origem=request.client.host if request.client else None)
    return _serializar_ata(ata)


@router.post("/api/atas/{id_ata}/publicar-no-site", summary="Preparar o texto da ata para o site (v6.3a): abre o documento público em texto, para tirar o dado pessoal e aprovar")
def preparar_ata_para_o_site(id_ata: int, request: Request, db: Session = Depends(get_db), usuario=Depends(exigir_permissao("documentos"))):
    ata = _buscar_ata_ou_404(db, id_ata)
    doc, acao = documentos_institucionais.preparar_ata_para_o_site(db, usuario, ata)
    if acao != "JA_EM_PREPARO":
        registrar_auditoria(
            db, usuario, "documentos_institucionais", acao, id_registro_afetado=doc.id_documento,
            dados_depois={"titulo": doc.titulo, "tipo": doc.tipo, "classificacao": doc.classificacao, "versao": doc.versao, "id_ata": ata.id_ata},
            ip_origem=request.client.host if request.client else None,
        )
    return {"id_documento": doc.id_documento, "situacao": doc.situacao, "versao": doc.versao}


@router.post("/api/atas/{id_ata}/documento-assinado", summary="Anexar o documento real, assinado e (se houver) protocolado no cartório")
async def anexar_documento_assinado(
    id_ata: int, request: Request, documento: UploadFile = File(...),
    numero_protocolo_cartorio: str | None = Form(None), data_protocolo_cartorio: str | None = Form(None),
    db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata),
):
    """v2.5.4b (achado do usuário 2026-09-16) - o `corpo_texto`/"assinar" do sistema não tem
    valor cartorial (não é assinatura ICP-Brasil) - o documento de verdade é assinado fora do
    sistema e anexado aqui só pra ficar tudo num lugar só. Aceita a qualquer status da ata
    (o documento físico pode existir antes ou depois do sistema "assinar" internamente)."""
    ata = _buscar_ata_ou_404(db, id_ata)
    extensao = os.path.splitext(documento.filename or "")[1].lower()
    if extensao not in EXTENSOES_DOCUMENTO_PERMITIDAS:
        raise HTTPException(status_code=400, detail="Formato não suportado. Use PDF, JPG ou PNG.")

    conteudo = await documento.read()
    if len(conteudo) > TAMANHO_MAXIMO_DOCUMENTO:
        raise HTTPException(status_code=400, detail="Arquivo muito grande (máximo 15MB).")

    # v5.4a - a ata assinada tem RG/CPF de quem assinou: vai para a biblioteca de Documentos como ORIGINAL PRIVADO
    # (classificação Restrita; download só autenticado, por permissão e auditado), nunca mais para `/uploads/atas`.
    # Nada se apaga: trocar o arquivo mantém o anterior no armazenamento; documento já publicado ganha nova versão.
    documento_anterior = ata.arquivo_documento_assinado
    doc, acao_do_documento = await run_in_threadpool(
        documentos_institucionais.anexar_documento_da_ata, db, usuario, ata, documento.filename, conteudo
    )
    ata.arquivo_documento_assinado = documentos_institucionais.caminho_do_original(doc.id_documento)
    ata.numero_protocolo_cartorio = numero_protocolo_cartorio or None
    ata.data_protocolo_cartorio = datetime.fromisoformat(data_protocolo_cartorio) if data_protocolo_cartorio else None
    db.commit()
    db.refresh(ata)
    ip = request.client.host if request.client else None
    registrar_auditoria(db, usuario, "documentos_institucionais", acao_do_documento, id_registro_afetado=doc.id_documento,
                        dados_depois={"titulo": doc.titulo, "tipo": doc.tipo, "classificacao": doc.classificacao, "versao": doc.versao}, ip_origem=ip)
    registrar_auditoria(
        db, usuario, "atas", "DOCUMENTO_ASSINADO_ANEXADO", id_registro_afetado=ata.id_ata,
        dados_depois={"numero_protocolo_cartorio": ata.numero_protocolo_cartorio, "id_documento": doc.id_documento, "documento_anterior": documento_anterior},
        ip_origem=ip,
    )
    return _serializar_ata(ata)


@router.post("/api/atas/{id_ata}/retificar", summary="Criar ata de retificação (correção nunca edita a original)")
def retificar_ata(id_ata: int, dados: AtaRetificar, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    original = _buscar_ata_ou_404(db, id_ata)
    if original.status != ASSINADA:
        raise HTTPException(status_code=400, detail="Só se retifica ata já assinada - ata em rascunho ainda pode ser atualizada (\"Atualizar o texto\").")

    retificacao = Ata(
        id_assembleia=original.id_assembleia, corpo_texto=original.corpo_texto,
        id_ata_retificada=original.id_ata, motivo_retificacao=dados.motivo, id_usuario_criacao=usuario.id_usuario,
    )
    db.add(retificacao)
    db.commit()
    db.refresh(retificacao)
    registrar_auditoria(
        db, usuario, "atas", "RETIFICACAO_CRIADA", id_registro_afetado=retificacao.id_ata,
        dados_antes={"id_ata_original": original.id_ata}, dados_depois={"motivo": dados.motivo},
        ip_origem=request.client.host if request.client else None,
    )
    return _serializar_ata(retificacao)


# ==========================================
# DELIBERAÇÕES
# ==========================================
def _serializar_deliberacao(d: Deliberacao) -> dict:
    return {
        "id_deliberacao": d.id_deliberacao, "id_ata": d.id_ata, "tipo": d.tipo, "texto": d.texto,
        "ano_exercicio": d.ano_exercicio, "status_execucao": d.status_execucao,
        "id_associado_responsavel": d.id_associado_responsavel,
        "prazo_execucao": d.prazo_execucao, "concluida_em": d.concluida_em, "observacao_conclusao": d.observacao_conclusao,
    }


@router.post("/api/atas/{id_ata}/deliberacoes", summary="Registrar deliberação vinculada à ata")
def criar_deliberacao(id_ata: int, dados: DeliberacaoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    _buscar_ata_ou_404(db, id_ata)
    if dados.tipo == APROVACAO_CONTAS and not parecer_existe_para_ano(db, dados.ano_exercicio):
        raise HTTPException(
            status_code=400,
            detail=f"Não existe parecer do Conselho Fiscal para o exercício {dados.ano_exercicio} (v2.6) - "
                   "obrigatório antes da assembleia de aprovação de contas.",
        )
    deliberacao = Deliberacao(
        id_ata=id_ata, id_item_pauta=dados.id_item_pauta, id_votacao=dados.id_votacao, tipo=dados.tipo,
        ano_exercicio=dados.ano_exercicio, texto=dados.texto, id_associado_responsavel=dados.id_associado_responsavel,
        prazo_execucao=dados.prazo_execucao, id_usuario_criacao=usuario.id_usuario,
    )
    db.add(deliberacao)
    db.commit()
    db.refresh(deliberacao)
    registrar_auditoria(db, usuario, "deliberacoes", "CREATE", id_registro_afetado=deliberacao.id_deliberacao, ip_origem=request.client.host if request.client else None)
    return _serializar_deliberacao(deliberacao)


@router.get("/api/atas/{id_ata}/deliberacoes", summary="Listar deliberações de uma ata")
def listar_deliberacoes_da_ata(id_ata: int, db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    deliberacoes = db.query(Deliberacao).filter(Deliberacao.id_ata == id_ata).all()
    return [_serializar_deliberacao(d) for d in deliberacoes]


@router.get("/api/deliberacoes/pendentes", summary="Painel da diretoria - deliberações pendentes de execução, cross-assembleia")
def listar_deliberacoes_pendentes(db: Session = Depends(get_db), _usuario=Depends(_quem_faz_a_ata)):
    pendentes = db.query(Deliberacao).filter(Deliberacao.status_execucao == PENDENTE).order_by(Deliberacao.criado_em).all()
    return [_serializar_deliberacao(d) for d in pendentes]


@router.get("/api/deliberacoes/concluidas", summary="Listar deliberações concluídas (vincular orçamento/reserva de contingência, v3.5, a quem aprovou)")
def listar_deliberacoes_concluidas(db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    concluidas = db.query(Deliberacao).filter(Deliberacao.status_execucao == CONCLUIDA).order_by(Deliberacao.criado_em.desc()).all()
    return [_serializar_deliberacao(d) for d in concluidas]


def _buscar_deliberacao_ou_404(db: Session, id_deliberacao: int) -> Deliberacao:
    deliberacao = db.query(Deliberacao).filter(Deliberacao.id_deliberacao == id_deliberacao).first()
    if not deliberacao:
        raise HTTPException(status_code=404, detail="Deliberação não encontrada.")
    return deliberacao


@router.post("/api/deliberacoes/{id_deliberacao}/concluir", summary="Concluir deliberação (aplica efeitos automáticos conforme o tipo)")
def concluir_deliberacao(id_deliberacao: int, dados: DeliberacaoConcluir, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    deliberacao = _buscar_deliberacao_ou_404(db, id_deliberacao)
    # v9.6t: a eleição dá posse, então segue a regra dos mandatos (quem registra, a fila e "ninguém registra o próprio")
    da_posse = dados.mandatos_criar if deliberacao.tipo == ELEICAO else []
    if da_posse:
        exigir_quem_registra_mandatos(db, usuario)
    if deliberacao.status_execucao != PENDENTE:
        raise HTTPException(status_code=400, detail=f"Deliberação está '{deliberacao.status_execucao}', só se conclui a partir de '{PENDENTE}'.")

    # A reeleição do Presidente e do 1º Secretário na mesma ata: quem conclui registra os mandatos dos outros; o dele fica por registrar e a
    # deliberação segue Pendente até o outro concluí-la com esse mandato. Só o próprio: recusa, e nada muda.
    proprios = [m for m in da_posse if e_a_propria_pessoa(db, usuario, m.id_associado)]
    dos_outros = [m for m in da_posse if m not in proprios]
    if proprios and not dos_outros:
        raise HTTPException(status_code=403, detail=RECUSA_DO_PROPRIO_MANDATO)
    # a posse do Presidente não entra na hora: vira o pedido que outra pessoa da Diretoria confirma (resposta do Presidente, 30/12/2026)
    trocas = [m for m in dos_outros if troca_da_presidencia.e_troca(db, m)]
    try:
        empossados = [dar_posse(db, usuario, m) for m in dos_outros if m not in trocas]  # todos ou nenhum: a primeira gravação, abaixo, leva todos
        if empossados:
            exigir_quem_registre_com_acesso(db, *empossados)
        pedidos = [troca_da_presidencia.pedir_a_posse(db, usuario, m) for m in trocas]
    except Exception:
        db.rollback()
        raise
    mandatos_criados = [m.id_mandato for m in empossados]
    espera_do_presidente = "A posse do Presidente espera a confirmação de outra pessoa da Diretoria, em Meu perfil > Meus cargos." if pedidos else None
    if proprios:
        db.commit()
        for mandato in empossados:
            auditar_posse(db, usuario, mandato, request)
        for troca in pedidos:
            troca_da_presidencia.auditar_o_pedido(db, usuario, troca, request)
        resposta = _serializar_deliberacao(deliberacao)
        resposta["mandatos_criados"] = mandatos_criados
        resposta["pendencia"] = (
            "Os outros mandatos foram registrados. Falta o seu, que você não pode registrar: a deliberação continua pendente até o Presidente "
            "ou o 1º Secretário em exercício (o outro, não você) concluí-la com o seu mandato."
            + (f" {espera_do_presidente}" if espera_do_presidente else "")
        )
        return resposta

    deliberacao.status_execucao = CONCLUIDA
    deliberacao.concluida_em = datetime.utcnow()
    deliberacao.observacao_conclusao = dados.observacao
    db.commit()
    for mandato in empossados:
        auditar_posse(db, usuario, mandato, request)
    for troca in pedidos:
        troca_da_presidencia.auditar_o_pedido(db, usuario, troca, request)

    nota_pendencia = " ".join(filter(None, [aplicar_efeitos_deliberacao(db, deliberacao, usuario), espera_do_presidente])) or None
    registrar_auditoria(
        db, usuario, "deliberacoes", "CONCLUIDA", id_registro_afetado=deliberacao.id_deliberacao,
        dados_depois={"mandatos_criados": mandatos_criados, "observacao": dados.observacao},
        ip_origem=request.client.host if request.client else None,
    )
    resposta = _serializar_deliberacao(deliberacao)
    resposta["mandatos_criados"] = mandatos_criados
    if nota_pendencia:
        resposta["pendencia"] = nota_pendencia
    return resposta


@router.post("/api/deliberacoes/{id_deliberacao}/revogar", summary="Revogar formalmente uma deliberação pendente")
def revogar_deliberacao(id_deliberacao: int, dados: DeliberacaoRevogar, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    deliberacao = _buscar_deliberacao_ou_404(db, id_deliberacao)
    if deliberacao.status_execucao != PENDENTE:
        raise HTTPException(status_code=400, detail=f"Deliberação está '{deliberacao.status_execucao}', só se revoga a partir de '{PENDENTE}'.")
    deliberacao.status_execucao = REVOGADA
    deliberacao.observacao_conclusao = dados.motivo
    db.commit()
    registrar_auditoria(db, usuario, "deliberacoes", "REVOGADA", id_registro_afetado=deliberacao.id_deliberacao, dados_depois={"motivo": dados.motivo}, ip_origem=request.client.host if request.client else None)
    return _serializar_deliberacao(deliberacao)


@router.post("/api/deliberacoes/{id_deliberacao}/certidao", summary="Emitir certidão de deliberação (extrato numerado)")
def emitir_certidao(id_deliberacao: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_quem_faz_a_ata)):
    deliberacao = _buscar_deliberacao_ou_404(db, id_deliberacao)
    if deliberacao.status_execucao != CONCLUIDA:
        raise HTTPException(status_code=400, detail=f"Só se emite certidão de deliberação concluída - esta está '{deliberacao.status_execucao}'.")
    numero = proximo_numero_certidao(db)
    texto = (
        f"CERTIDÃO DE DELIBERAÇÃO Nº {numero}\n\n"
        f"Tipo: {deliberacao.tipo}\nTexto: {deliberacao.texto}\n"
        f"Status de execução: {deliberacao.status_execucao}\n"
    )
    certidao = CertidaoDeliberacao(id_deliberacao=id_deliberacao, numero_sequencial=numero, texto_gerado=texto, id_usuario_emissao=usuario.id_usuario)
    db.add(certidao)
    db.commit()
    db.refresh(certidao)
    registrar_auditoria(db, usuario, "certidoes_deliberacao", "CREATE", id_registro_afetado=certidao.id_certidao, ip_origem=request.client.host if request.client else None)
    return {"id_certidao": certidao.id_certidao, "numero_sequencial": certidao.numero_sequencial, "texto_gerado": certidao.texto_gerado}


@router.get("/api/deliberacoes/{id_deliberacao}/certidoes", summary="Listar certidões já emitidas de uma deliberação")
def listar_certidoes(id_deliberacao: int, db: Session = Depends(get_db), _usuario=Depends(get_current_user)):
    certidoes = db.query(CertidaoDeliberacao).filter(CertidaoDeliberacao.id_deliberacao == id_deliberacao).order_by(CertidaoDeliberacao.numero_sequencial).all()
    return [{"id_certidao": c.id_certidao, "numero_sequencial": c.numero_sequencial, "emitida_em": c.emitida_em} for c in certidoes]
