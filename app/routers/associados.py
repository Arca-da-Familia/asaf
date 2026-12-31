from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, File
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime, date, timezone
import logging
import os
import re
from typing import Optional

import httpx2

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado, Endereco, DependenteFamiliar, DocumentoAnexo, HistoricoCargo
from app.models.core import NivelAcesso, Usuario
from app.models.pessoas import Papel, Pessoa
from app.models.financeiro import PlanoDeContribuicao, TituloFinanceiro
from app.schemas.associados import (
    AssociadoMasterCriar,
    AssociadoAdminUpdate,
    AssociadoPerfilUpdate,
    ConcederAcessoCriar,
    ContribuicaoDoAssociadoAtualizar,
    DependenteAtualizar,
    DependenteCriar,
    DependentePessoaCriar,
    HistoricoCargoCriar,
    HistoricoCargoEncerrar,
)
from app.security import exigir_alguma_permissao, exigir_permissao, get_current_user, hash_senha, usuario_tem_permissao, validar_senha_forte
from app.services import armazenamento, automaticos_de_associado, carteirinha, contribuicoes, cpf_protegido
from app.services.categoria_associado import calcular_categoria
from app.services.busca import numero_que_cabe_no_banco
from app.services.catalogos import validar_codigo_em_catalogo
from app.services.duplicidade import detectar_cadastro_duplicado
from app.services.fuso import ao_meio_dia, para_belem
from app.services.linha_do_tempo import publicar_evento_linha_do_tempo
from app.services.matricula import proximo_numero_matricula

LOG = logging.getLogger(__name__)
router = APIRouter()
_permissao_associados = exigir_permissao("associados")
_permissao_seletor_de_associado = exigir_alguma_permissao("associados", "financeiro", "projetos")
# v9.6a - a forma de pagamento da contribuição: a secretaria marca no cadastro, o Tesoureiro também pode (é dado da cobrança)
_permissao_contribuicao = exigir_alguma_permissao("associados", "financeiro")


def _associado_do_proprio_ou_de_quem_tem_permissao(db: Session, usuario: Usuario, id_associado: int) -> Associado:
    """v5.4c (achado AO VIVO ao varrer a API sem login, 2026-10-05): a ficha de um associado só é do próprio dono dela ou de quem tem
    a permissão `associados`. Rotas antigas do protótipo abriam isso para QUALQUER pessoa na internet, só com o número do associado.

    v9.6s (achado A8 da revisão de 23/11/2026): quem não é o dono nem tem a permissão recebe a MESMA recusa para o número que existe e o que
    não existe; antes, o 404 de um e o 403 do outro contavam a qualquer conta com login quais números de associado existem. Quem cuida do
    cadastro continua sabendo que o número não existe."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if associado is not None and associado.id_usuario == usuario.id_usuario:
        return associado
    if not usuario_tem_permissao(db, usuario, "associados"):
        raise HTTPException(status_code=403, detail="Sem permissão para esta ficha.")
    if associado is None:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    return associado

@router.post("/associados-master/", summary="Cadastrar Ficha Master")
def cadastrar_ficha_master(
    dados: AssociadoMasterCriar, db: Session = Depends(get_db),
    usuario: Usuario = Depends(_permissao_associados),
):
    # v5.4c: antes o login era OPCIONAL (restos do protótipo): qualquer pessoa cadastrava associados direto, sem passar pela proposta de
    # filiação e sem conferência. A porta pública é a proposta (`/api/filiacao/propor`); o cadastro direto é de quem cuida do cadastro.
    if db.query(Associado).filter(Associado.cpf == dados.cpf).first():
        raise HTTPException(status_code=400, detail="Este CPF já está arrolado.")

    # v1.8 - CPF nunca bate por erro de digitação (por isso o bloqueio acima não pega o caso
    # real). Nome + pelo menos outro dado pessoal batendo é bloqueio, não sinal - decisão do
    # usuário de não deixar cadastrar em vez de mesclar depois. Só quem tem a permissão
    # `forcar_cadastro_duplicado` (Presidente, por padrão) pode passar por cima, de propósito.
    parecido = detectar_cadastro_duplicado(
        db, dados.nome_completo, data_nascimento=(
            datetime.combine(dados.data_nascimento, datetime.min.time()) if dados.data_nascimento else None
        ),
        telefone_whatsapp=dados.telefone_whatsapp, email_contato=dados.email_contato,
    )
    if parecido:
        pode_forcar = dados.forcar and usuario_tem_permissao(db, usuario, "forcar_cadastro_duplicado")
        if not pode_forcar:
            raise HTTPException(
                status_code=409,
                detail=f"Já existe um cadastro parecido: '{parecido.nome_completo}' - confirme que não é a mesma "
                       "pessoa antes de continuar. Só um Presidente pode forçar este cadastro mesmo assim.",
            )
        registrar_auditoria(
            db, usuario, "associados", "CADASTRO_DUPLICADO_FORCADO",
            dados_depois={"nome_completo": dados.nome_completo, "id_pessoa_parecida": parecido.id_pessoa},
        )

    try:
        novo_associado = Associado(
            nome_completo=dados.nome_completo, cpf=dados.cpf,
            email_contato=dados.email_contato, telefone_whatsapp=dados.telefone_whatsapp,
            categoria=dados.categoria,
            data_nascimento=datetime.combine(dados.data_nascimento, datetime.min.time()) if dados.data_nascimento else None,
            estado_civil=dados.estado_civil,
            profissao=dados.profissao, naturalidade=dados.naturalidade,
            numero_matricula=proximo_numero_matricula(db),  # v1.2
        )
        if dados.data_admissao:
            novo_associado.data_admissao = ao_meio_dia(dados.data_admissao)
        db.add(novo_associado)
        db.commit()
        db.refresh(novo_associado)

        # v1.0 - toda Pessoa que vira Associado ganha o papel "associado" marcado (N:N -
        # a mesma pessoa pode acumular outros papéis depois, sem recadastro).
        db.add(Papel(id_pessoa=novo_associado.id_pessoa, tipo_papel="associado"))
        db.commit()

        novo_endereco = Endereco(
            id_associado=novo_associado.id_associado, cep=dados.cep,
            logradouro=dados.logradouro, numero=dados.numero,
            bairro=dados.bairro, cidade=dados.cidade, estado=dados.estado
        )
        db.add(novo_endereco)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Não foi possível cadastrar: CPF já existe ou dado inválido.")
    return {"mensagem": f"Ficha de {novo_associado.nome_completo} criada com sucesso!", "id_associado": novo_associado.id_associado}


def _associados_filtrados(db: Session, busca: Optional[str] = None, situacao: Optional[str] = None, categoria: Optional[str] = None):
    """v5.4h - os filtros da lista de associados feitos no banco: o nome, o CPF (só os números), o e-mail, o telefone ou a matrícula contêm a busca; a
    situação e a categoria são exatas."""
    consulta = db.query(Associado).join(Pessoa, Associado.id_pessoa == Pessoa.id_pessoa)
    if situacao:
        consulta = consulta.filter(Associado.status_arrolamento == situacao)
    if categoria:
        consulta = consulta.filter(Associado.categoria == categoria)
    texto = (busca or "").strip()
    if texto:
        # só um texto com cara de número (CPF ou telefone, com ou sem pontuação) vira busca pelos dígitos: com letras junto ("Maria 2", um trecho de e-mail) os dígitos
        # soltos casariam com o CPF ou o telefone de qualquer pessoa
        so_numero = re.fullmatch(r"[\d\s.\-/()+]+", texto) is not None
        digitos = "".join(c for c in texto if c.isdigit()) if so_numero else ""
        condicoes = [Pessoa.nome_completo.ilike(f"%{texto}%"), Pessoa.email_contato.ilike(f"%{texto}%")]
        if digitos:
            # v7.3f (achado do Ponto de Revisão da FASE 7, 2/3): o CPF só pelo número INTEIRO - a busca por pedaço deixava descobrir o número dígito a dígito
            # (testando prefixos e vendo se a pessoa continuava na lista), o que desfazia o CPF escondido
            if len(digitos) == 11:
                condicoes.append(Pessoa.cpf == digitos)
            condicoes.append(Pessoa.telefone_whatsapp.contains(digitos))
            matricula = numero_que_cabe_no_banco(texto)
            if matricula is not None:
                condicoes.append(Associado.numero_matricula == matricula)
        consulta = consulta.filter(or_(*condicoes))
    return consulta


@router.get("/api/associados/", summary="Listar associados (com busca, filtros e, se `pagina` vier, paginados)")
def listar_associados(
    busca: Optional[str] = None, situacao: Optional[str] = None, categoria: Optional[str] = None,
    pagina: Optional[int] = Query(None, ge=1), por_pagina: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados),
):
    """v3.0.2 (achado 2026-09-15) - o painel React só tinha `/api/associados/busca-simples`
    (id+nome, pra seletor); a página HTML `/admin/secretaria` (removida no mesmo dia - protótipo
    pré-plano) nunca devolvia JSON. Esta é a listagem de verdade que alimenta a tela
    `/associados` do painel único.

    v5.4h - com `pagina`, devolve só aquela página (o total vem de `/api/associados/resumo`); sem `pagina`, devolve todos, como sempre (os seletores e
    conferências que precisam do quadro inteiro seguem funcionando)."""
    consulta = _associados_filtrados(db, busca, situacao, categoria).order_by(Pessoa.nome_completo, Associado.id_associado)
    if pagina is not None:
        consulta = consulta.offset((pagina - 1) * por_pagina).limit(por_pagina)
    associados = consulta.all()
    return [
        {
            "id_associado": a.id_associado,
            "nome_completo": a.nome_completo,
            "cpf_mascarado": cpf_protegido.mascarar(a.cpf),  # v7.3a: o completo só por "Mostrar o CPF" (app/services/cpf_protegido.py)
            "categoria": a.categoria,
            "status_arrolamento": a.status_arrolamento,
            "email_contato": a.email_contato,
            "telefone_whatsapp": a.telefone_whatsapp,
            "numero_matricula": a.numero_matricula,
            "tem_acesso": a.id_usuario is not None,
        }
        for a in associados
    ]


@router.post("/api/associados/{id_associado}/conceder-acesso", summary="Conceder acesso (usuário/senha) a um associado")
def conceder_acesso(id_associado: int, dados: ConcederAcessoCriar, db: Session = Depends(get_db), usuario_secretaria: Usuario = Depends(_permissao_associados)):
    """v3.0 (achado 2026-09-15) - cadastrar a ficha (`/associados-master/`) nunca criou login
    pra a pessoa; isso aqui fecha esse buraco. A secretaria define uma senha provisória
    (`Usuario.senha_provisoria=True`) que o associado É OBRIGADO a trocar - `POST /auth/login`
    devolve a flag pro front-end forçar a troca antes de deixar usar o resto do sistema."""
    # v9.6s (achado A1 da revisão de 23/11/2026): quem só cuida do cadastro (`associados`) escolhia o nível da conta nova e criava assim uma
    # conta de nível Presidente, com a senha que ele mesmo definia. Escolher o nível é de quem gerencia os níveis de acesso; os demais dão o
    # nível padrão (a tela nunca manda `id_nivel`). A recusa vem ANTES de procurar o associado e o nível: é igual para o que existe e o que não.
    if dados.id_nivel is not None and not usuario_tem_permissao(db, usuario_secretaria, "gerenciar_acesso"):
        raise HTTPException(
            status_code=403, detail="Só quem gerencia os níveis de acesso pode escolher o nível da conta. Sem escolher, a conta nasce no nível Associado.",
        )
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if associado.id_usuario is not None:
        raise HTTPException(status_code=400, detail="Este associado já tem acesso concedido.")

    erro = validar_senha_forte(dados.senha_provisoria)
    if erro:
        raise HTTPException(status_code=400, detail=erro)

    id_nivel = dados.id_nivel
    if id_nivel is None:
        nivel_padrao = db.query(NivelAcesso).filter(NivelAcesso.nome_nivel == "Associado").first()
        if not nivel_padrao:
            raise HTTPException(status_code=500, detail="Catálogo de níveis de acesso não foi semeado ainda - reinicie o servidor.")
        id_nivel = nivel_padrao.id_nivel
    elif not db.query(NivelAcesso).filter(NivelAcesso.id_nivel == id_nivel).first():
        raise HTTPException(status_code=404, detail="Nível de acesso não encontrado.")

    novo_usuario = Usuario(email=dados.email, senha_hash=hash_senha(dados.senha_provisoria), id_nivel=id_nivel, senha_provisoria=True)
    db.add(novo_usuario)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe um usuário com esse e-mail.")
    associado.id_usuario = novo_usuario.id_usuario
    automaticos_de_associado.boas_vindas_no_sino(db, novo_usuario.id_usuario)  # v6.2d: o primeiro aviso do sino é o de boas-vindas
    db.commit()
    registrar_auditoria(
        db, usuario_secretaria, "usuarios", "CONCESSAO_ACESSO", id_registro_afetado=novo_usuario.id_usuario,
        dados_depois={"id_associado": id_associado, "id_nivel": id_nivel},
    )
    return {"mensagem": "Acesso concedido. Entregue a senha provisória ao associado - ele será obrigado a trocá-la no primeiro login.", "id_usuario": novo_usuario.id_usuario}


@router.get("/api/associados/{id_associado}/cargos", summary="Listar histórico de cargos")
def listar_cargos(id_associado: int, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados)):
    cargos = db.query(HistoricoCargo).filter(HistoricoCargo.id_associado == id_associado).order_by(HistoricoCargo.data_posse.desc()).all()
    return [{
        "id_historico": c.id_historico,
        "titulo_cargo": c.titulo_cargo,
        "data_posse": c.data_posse.date().isoformat() if c.data_posse else None,
        "data_saida": c.data_saida.date().isoformat() if c.data_saida else None
    } for c in cargos]


@router.post("/api/associados/{id_associado}/cargos", summary="Registrar posse em cargo")
def criar_cargo(id_associado: int, dados: HistoricoCargoCriar, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    novo = HistoricoCargo(
        id_associado=id_associado, titulo_cargo=dados.titulo_cargo,
        data_posse=datetime.combine(dados.data_posse, datetime.min.time())
    )
    db.add(novo)
    db.commit()
    db.refresh(novo)
    publicar_evento_linha_do_tempo(
        db, associado.id_pessoa, "cargos", "CARGO_INICIADO", f"Assumiu o cargo de {dados.titulo_cargo}",
        data_evento=novo.data_posse,
    )
    registrar_auditoria(db, usuario, "historico_cargos", "CREATE", id_registro_afetado=novo.id_historico, dados_depois={"id_associado": id_associado, "titulo_cargo": dados.titulo_cargo})
    return {"mensagem": "Posse registrada.", "id_historico": novo.id_historico}


@router.put("/api/cargos/{id_historico}/encerrar", summary="Registrar saída do cargo")
def encerrar_cargo(id_historico: int, dados: HistoricoCargoEncerrar, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    cargo = db.query(HistoricoCargo).filter(HistoricoCargo.id_historico == id_historico).first()
    if not cargo:
        raise HTTPException(status_code=404, detail="Registro de cargo não encontrado.")
    associado = db.query(Associado).filter(Associado.id_associado == cargo.id_associado).first()
    cargo.data_saida = datetime.combine(dados.data_saida, datetime.min.time())
    db.commit()
    if associado:
        publicar_evento_linha_do_tempo(
            db, associado.id_pessoa, "cargos", "CARGO_ENCERRADO", f"Deixou o cargo de {cargo.titulo_cargo}",
            data_evento=cargo.data_saida,
        )
    registrar_auditoria(db, usuario, "historico_cargos", "UPDATE", id_registro_afetado=id_historico, dados_depois={"data_saida": cargo.data_saida.isoformat()})
    return {"mensagem": "Saída do cargo registrada."}


@router.delete("/api/cargos/{id_historico}", summary="Remover registro de cargo")
def remover_cargo(id_historico: int, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    cargo = db.query(HistoricoCargo).filter(HistoricoCargo.id_historico == id_historico).first()
    if not cargo:
        raise HTTPException(status_code=404, detail="Registro de cargo não encontrado.")
    db.delete(cargo)
    db.commit()
    registrar_auditoria(db, usuario, "historico_cargos", "DELETE", id_registro_afetado=id_historico)
    return {"mensagem": "Registro removido."}


@router.put("/api/associados/{id_associado}", summary="Admin - Editar Associado")
def admin_editar_associado(id_associado: int, dados: AssociadoAdminUpdate, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    """v2.5.1 (achado 2026-09-15) - este endpoint nunca teve autenticação nem auditoria, mesma
    classe de pendência já corrigida no financeiro (v3.0, item 0). Corrigido ao construir a tela
    real de edição no painel único."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")

    dados_antes = {
        "nome_completo": associado.nome_completo, "email_contato": associado.email_contato,
        "telefone_whatsapp": associado.telefone_whatsapp, "categoria": associado.categoria,
    }
    # a data de entrada não muda a situação, a experiência nem o voto: só a partir de que mês se cobra e o que a credencial e os relatórios mostram
    entrada = para_belem(associado.data_admissao).date() if associado.data_admissao else None
    if dados.data_admissao and dados.data_admissao != entrada:
        if associado.data_desligamento and dados.data_admissao > associado.data_desligamento.date():
            raise HTTPException(status_code=409, detail=f"A data de entrada não pode ser depois do desligamento ({associado.data_desligamento:%d/%m/%Y}).")
        contribuicoes.exigir_entrada_sem_cobranca_anterior(db, associado, dados.data_admissao)
        dados_antes["data_admissao"] = entrada
        associado.data_admissao = ao_meio_dia(dados.data_admissao)
    associado.nome_completo = dados.nome_completo
    associado.email_contato = dados.email_contato or associado.email_contato
    associado.telefone_whatsapp = dados.telefone_whatsapp or associado.telefone_whatsapp
    associado.categoria = dados.categoria
    # v1.1 - status_arrolamento saiu do schema de propósito: não é mais editável à mão aqui,
    # vira função (app/services/categoria_associado.py), disparada por evento financeiro.
    associado.estado_civil = dados.estado_civil
    associado.profissao = dados.profissao
    associado.naturalidade = dados.naturalidade
    associado.data_nascimento = datetime.combine(dados.data_nascimento, datetime.min.time()) if dados.data_nascimento else None

    endereco = db.query(Endereco).filter(Endereco.id_associado == id_associado).first()
    preenchidos = {campo: valor for campo in ("cep", "logradouro", "numero", "bairro", "cidade", "estado") if (valor := getattr(dados, campo))}
    if preenchidos and not endereco:
        endereco = Endereco(id_associado=id_associado)
        db.add(endereco)
    for campo, valor in preenchidos.items():
        setattr(endereco, campo, valor)

    db.commit()
    registrar_auditoria(
        db, usuario, "associados", "UPDATE", id_registro_afetado=id_associado,
        dados_antes=dados_antes,
        dados_depois={
            "nome_completo": associado.nome_completo, "email_contato": associado.email_contato, "telefone_whatsapp": associado.telefone_whatsapp,
            "categoria": associado.categoria, **({"data_admissao": dados.data_admissao} if "data_admissao" in dados_antes else {}),
        },
    )
    return {"mensagem": "Ficha master atualizada com sucesso!"}


def _opcoes_de_contribuicao(db: Session, associado: Associado) -> list[dict]:
    """v9.6a - os planos ativos da categoria do associado, um por forma de pagamento (mensal, semestral...), com o valor de hoje."""
    planos = (
        db.query(PlanoDeContribuicao)
        .filter(PlanoDeContribuicao.ativo.is_(True), PlanoDeContribuicao.categoria == associado.categoria)
        .order_by(PlanoDeContribuicao.id_plano)
        .all()
    )
    opcoes, vistas = [], set()
    for plano in planos:
        meses = contribuicoes.meses_da_periodicidade(plano.periodicidade)
        chave = (plano.periodicidade or "").strip().lower()
        if meses is None or chave in vistas:
            continue
        vistas.add(chave)
        try:
            valor = contribuicoes.valor_vigente(db, plano.id_plano, datetime.utcnow())
        except HTTPException:
            valor = None
        opcoes.append({
            "periodicidade": plano.periodicidade, "id_plano": plano.id_plano, "descricao": plano.descricao, "valor": valor,
            "meses": meses, "quando_cobra": contribuicoes.quando_cobra(meses), "dia_vencimento": plano.dia_vencimento,
        })
    return sorted(opcoes, key=lambda o: o["meses"])


@router.get("/api/associados/{id_associado}/contribuicao", summary="Admin - Forma de pagamento da contribuição do associado")
def ver_contribuicao_do_associado(id_associado: int, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_contribuicao)):
    """v9.6a - a forma de pagamento que o associado escolheu e as que a categoria dele oferece (decisão do Presidente, 21/11/2026)."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    opcoes = _opcoes_de_contribuicao(db, associado)
    escolhida = (associado.periodicidade_contribuicao or "Mensal").strip()
    return {
        "id_associado": associado.id_associado, "categoria": associado.categoria, "periodicidade": escolhida,
        "tem_plano": any(o["periodicidade"].strip().lower() == escolhida.lower() for o in opcoes),
        "opcoes": opcoes,
    }


@router.put("/api/associados/{id_associado}/contribuicao", summary="Admin - Mudar a forma de pagamento da contribuição do associado")
def mudar_contribuicao_do_associado(
    id_associado: int, dados: ContribuicaoDoAssociadoAtualizar, request: Request, db: Session = Depends(get_db),
    usuario: Usuario = Depends(_permissao_contribuicao),
):
    """v9.6a - marca no cadastro a forma de pagamento (mensal ou semestral) que o associado escolheu; só uma que a categoria dele tem plano
    ativo. Vale a partir da próxima cobrança: o que já foi cobrado não muda, e nenhum mês é cobrado duas vezes (gerar_cobrancas)."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    pedida = (dados.periodicidade or "").strip().lower()
    opcao = next((o for o in _opcoes_de_contribuicao(db, associado) if o["periodicidade"].strip().lower() == pedida), None)
    if opcao is None:
        raise HTTPException(
            status_code=400,
            detail=f"A categoria {associado.categoria} não tem plano {pedida or '(vazio)'} ativo: escolha uma das formas de pagamento oferecidas.",
        )
    antes = (associado.periodicidade_contribuicao or "Mensal").strip()
    if antes.lower() == pedida:
        return {"mensagem": "Nada mudou: essa já é a forma de pagamento do associado.", "periodicidade": antes}
    associado.periodicidade_contribuicao = opcao["periodicidade"]
    db.commit()
    registrar_auditoria(
        db, usuario, "associados", "CONTRIBUICAO_ALTERADA", id_registro_afetado=associado.id_associado,
        dados_antes={"periodicidade_contribuicao": antes}, dados_depois={"periodicidade_contribuicao": opcao["periodicidade"]},
        ip_origem=request.client.host if request.client else None,
    )
    return {"mensagem": f"Forma de pagamento mudada para {opcao['periodicidade'].lower()}.", "periodicidade": opcao["periodicidade"]}


@router.put("/api/meu-perfil/{id_associado}", summary="Associado - Autoatendimento")
def associado_atualizar_perfil(
    id_associado: int, dados: AssociadoPerfilUpdate, db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_current_user),
):
    associado = _associado_do_proprio_ou_de_quem_tem_permissao(db, usuario, id_associado)
    antes = {"email_contato": associado.email_contato, "telefone_whatsapp": associado.telefone_whatsapp}
    endereco = db.query(Endereco).filter(Endereco.id_associado == id_associado).first()
    
    
    # Atualiza Contato
    associado.email_contato = dados.email_contato
    associado.telefone_whatsapp = dados.telefone_whatsapp

    # Atualiza dados complementares (nome, CPF, categoria e status continuam só administrativos)
    associado.data_nascimento = datetime.combine(dados.data_nascimento, datetime.min.time()) if dados.data_nascimento else None
    associado.estado_civil = dados.estado_civil
    associado.profissao = dados.profissao
    associado.naturalidade = dados.naturalidade

    # Atualiza Endereço
    if not endereco:
        endereco = Endereco(id_associado=id_associado)
        db.add(endereco)
    endereco.logradouro = dados.logradouro
    endereco.numero = dados.numero
    endereco.bairro = dados.bairro
    endereco.cidade = dados.cidade
    endereco.estado = dados.estado

    db.commit()
    registrar_auditoria(
        db, usuario, "associados", "UPDATE_PERFIL", id_registro_afetado=id_associado, dados_antes=antes,
        dados_depois={"email_contato": associado.email_contato, "telefone_whatsapp": associado.telefone_whatsapp},
    )
    return {"mensagem": "Seus dados foram atualizados com sucesso!"}


# ==========================================
# CATEGORIA CALCULADA E COMPLETUDE DO CADASTRO (v1.1)
# ==========================================
@router.get("/api/associados/{id_associado}/categoria-calculada", summary="Recalcular e comparar a categoria de um associado")
def obter_categoria_calculada(id_associado: int, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    """O cálculo (a partir do financeiro) é a fonte da verdade - `status_arrolamento` no banco
    é só um cache atualizado por evento. Este endpoint mostra os dois lado a lado, útil pra
    conferir se o materializado está desatualizado (ex.: passou o prazo de tolerância sem
    nenhum evento financeiro novo acontecer)."""
    _associado_do_proprio_ou_de_quem_tem_permissao(db, usuario, id_associado)
    materializada = db.query(Associado.status_arrolamento).filter(Associado.id_associado == id_associado).scalar()
    calculada_agora = calcular_categoria(db, id_associado)
    return {
        "status_arrolamento_materializado": materializada,
        "categoria_calculada_agora": calculada_agora,
        "desatualizado": materializada in ("Ativo - Em Dia", "Ativo - Inadimplente", None, "") and materializada != calculada_agora,
    }


@router.get("/api/associados/{id_associado}/completude", summary="Percentual de preenchimento do cadastro")
def obter_completude_cadastro(id_associado: int, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    associado = _associado_do_proprio_ou_de_quem_tem_permissao(db, usuario, id_associado)
    endereco = db.query(Endereco).filter(Endereco.id_associado == id_associado).first()

    campos = {
        "nome_completo": bool(associado.nome_completo),
        "cpf": bool(associado.cpf),
        "email_contato": bool(associado.email_contato),
        "telefone_whatsapp": bool(associado.telefone_whatsapp),
        "data_nascimento": bool(associado.data_nascimento),
        "estado_civil": bool(associado.estado_civil),
        "profissao": bool(associado.profissao),
        "naturalidade": bool(associado.naturalidade),
        "foto": bool(associado.foto),
        "endereco": bool(endereco and endereco.cep),
    }
    preenchidos = sum(campos.values())
    total = len(campos)
    return {
        "percentual": round(100 * preenchidos / total),
        "campos_faltando": [campo for campo, ok in campos.items() if not ok],
    }


@router.get("/api/cep/{cep}", summary="Consultar endereço por CEP (autopreenchimento)")
def consultar_cep(cep: str):
    """v1.1 - autopreenchimento de endereço e validação de "CEP existente". Serviço externo
    (ViaCEP, gratuito, sem chave) - melhor esforço: se estiver fora do ar, quem chama decide se
    bloqueia ou deixa o usuário preencher manualmente (não trava o cadastro por causa de um
    serviço de terceiro fora do ar)."""
    digitos = re.sub(r"\D", "", cep)
    if len(digitos) != 8:
        raise HTTPException(status_code=422, detail="CEP deve conter 8 dígitos.")
    try:
        resposta = httpx2.get(f"https://viacep.com.br/ws/{digitos}/json/", timeout=5.0)
        resposta.raise_for_status()
        dados = resposta.json()
    except httpx2.HTTPError as erro:
        # 10/11: na produção o ViaCEP passou a falhar (na homologação, com o mesmo código, responde); o log diz o porquê - o tipo do erro e o
        # código HTTP do ViaCEP, sem o CEP consultado
        resposta_do_viacep = getattr(erro, "response", None)
        LOG.warning(
            "consulta de CEP ao ViaCEP falhou: %s (HTTP %s)",
            type(erro).__name__, getattr(resposta_do_viacep, "status_code", "-"),
        )
        raise HTTPException(status_code=503, detail="Serviço de CEP indisponível no momento - preencha manualmente.")
    if dados.get("erro"):
        raise HTTPException(status_code=404, detail="CEP não encontrado.")
    return {
        "cep": digitos, "logradouro": dados.get("logradouro", ""), "bairro": dados.get("bairro", ""),
        "cidade": dados.get("localidade", ""), "estado": dados.get("uf", ""),
    }


# ==========================================
# LISTAS CONFIGURÁVEIS (categorias, status, estado civil, parentesco...)
# ==========================================

@router.get("/api/associados/resumo", summary="Quantos associados há, pelos mesmos filtros da lista, e como se dividem por situação e categoria")
def resumir_associados(
    busca: Optional[str] = None, situacao: Optional[str] = None, categoria: Optional[str] = None,
    db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados),
):
    """v5.4h - `total` respeita todos os filtros; as divisões por situação e por categoria respeitam só a busca (para a tela mostrar o que há em cada filtro)."""
    total = _associados_filtrados(db, busca, situacao, categoria).count()
    so_a_busca = _associados_filtrados(db, busca).subquery()
    por_situacao = dict(db.query(so_a_busca.c.status_arrolamento, func.count()).group_by(so_a_busca.c.status_arrolamento).all())
    por_categoria = dict(db.query(so_a_busca.c.categoria, func.count()).group_by(so_a_busca.c.categoria).all())
    return {"total": total, "por_situacao": por_situacao, "por_categoria": por_categoria}


@router.get("/api/associados/busca-simples", summary="Buscar associados para vincular (seletores)")
def buscar_associados_simples(excluir: int = None, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_seletor_de_associado)):
    # só id, nome e o CPF escondido (v7.3a: `***.***.***-NN`, o formato único): o suficiente para escolher o associado em um título, uma isenção ou uma delegação sem que quem
    # cuida do financeiro precise da ficha completa (CPF, e-mail, telefone), que continua exigindo a permissão "associados".
    # order_by direto em Associado.nome_completo não funciona - é association_proxy (v1.0), não
    # coluna de verdade; precisa ordenar pela Pessoa via join.
    consulta = db.query(Associado).join(Pessoa)
    if excluir is not None:
        consulta = consulta.filter(Associado.id_associado != excluir)
    associados = consulta.order_by(Pessoa.nome_completo).all()
    return [{
        "id_associado": a.id_associado,
        "nome_completo": a.nome_completo,
        "cpf_mascarado": cpf_protegido.mascarar(a.cpf),
    } for a in associados]


@router.get("/api/associados/{id_associado:int}", summary="Detalhe de um associado")
def obter_associado(id_associado: int, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados)):
    """v2.5.1 - não existia leitura de um associado só (a listagem devolve tudo de todo mundo);
    a tela de edição do painel precisa disso pra pré-carregar o formulário.

    Achado real ao rodar a suíte completa: sem o conversor `:int` no path, "/api/associados/{id_associado}"
    também batia estruturalmente em rotas literais deste mesmo prefixo declaradas depois (aqui e
    em outros routers, ex.: `/api/associados/exportar` em app/routers/importacao.py) - o FastAPI
    casa rota por ordem de registro, tentava converter a string literal pra `int`, falhava e
    devolvia 422 no lugar da resposta esperada. O conversor restringe o padrão a dígitos, então
    nenhuma rota literal deste prefixo colide de novo, não importa a ordem de declaração/inclusão
    de router."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    endereco = db.query(Endereco).filter(Endereco.id_associado == id_associado).first()
    return {
        "id_associado": associado.id_associado,
        "id_pessoa": associado.id_pessoa,
        "id_usuario": associado.id_usuario,  # v5.4c: a ficha oferece "redefinir o segundo passo" de quem tem acesso
        "nome_completo": associado.nome_completo,
        "cpf_mascarado": cpf_protegido.mascarar(associado.cpf),
        "email_contato": associado.email_contato,
        "telefone_whatsapp": associado.telefone_whatsapp,
        "categoria": associado.categoria,
        "status_arrolamento": associado.status_arrolamento,
        "foto": associado.foto,
        "numero_matricula": associado.numero_matricula,
        "data_nascimento": associado.data_nascimento.date().isoformat() if associado.data_nascimento else None,
        "data_admissao": para_belem(associado.data_admissao).date().isoformat() if associado.data_admissao else None,
        "estado_civil": associado.estado_civil,
        "profissao": associado.profissao,
        "naturalidade": associado.naturalidade,
        "endereco": {
            "cep": endereco.cep if endereco else "",
            "logradouro": endereco.logradouro if endereco else "",
            "numero": endereco.numero if endereco else "",
            "bairro": endereco.bairro if endereco else "",
            "cidade": endereco.cidade if endereco else "",
            "estado": endereco.estado if endereco else "",
        },
    }


# ==========================================
# DEPENDENTES/FAMÍLIA (v1.7 - vínculo entre Pessoas, não mais entre Associados)
#
# As duas rotas legadas abaixo (/api/associados/.../dependentes) continuam funcionando
# exatamente como antes - mesmo contrato JSON, sem autenticação (protótipo antigo ainda em
# produção, mesmo padrão de compatibilidade já usado desde a v0.3.1 pros catálogos) - só que
# por baixo já usam a tabela reformada (`id_pessoa_titular`/`id_pessoa_vinculada`). As rotas
# novas (/api/pessoas/.../dependentes), com autenticação e permissão de verdade, são o caminho
# que permite o caso que a v1.7 existe pra resolver: um dependente que ainda NÃO é associado.
# ==========================================
@router.get("/api/associados/{id_associado}/dependentes", summary="Listar dependentes de um associado (legado)")
def listar_dependentes(id_associado: int, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados)):
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        return []
    deps = db.query(DependenteFamiliar).filter(DependenteFamiliar.id_pessoa_titular == associado.id_pessoa).all()
    resultado = []
    for d in deps:
        vinculado = db.query(Associado).filter(Associado.id_pessoa == d.id_pessoa_vinculada).first()
        resultado.append({
            "id_dependente": d.id_dependente,
            "grau_parentesco": d.grau_parentesco,
            "id_associado_vinculado": vinculado.id_associado if vinculado else None,
            "nome_completo": vinculado.nome_completo if vinculado else "(pessoa sem cadastro de associado)",
            "foto": vinculado.foto if vinculado else None,
            "data_nascimento": vinculado.data_nascimento.date().isoformat() if vinculado and vinculado.data_nascimento else None
        })
    return resultado


@router.post("/api/associados/{id_associado}/dependentes", summary="Adicionar vínculo familiar entre dois associados (legado)")
def criar_dependente(id_associado: int, dados: DependenteCriar, db: Session = Depends(get_db), _usuario: Usuario = Depends(_permissao_associados)):
    titular = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not titular:
        raise HTTPException(status_code=404, detail="Associado titular não encontrado.")
    if dados.id_associado_vinculado == id_associado:
        raise HTTPException(status_code=400, detail="Um associado não pode ser familiar de si mesmo.")
    vinculado = db.query(Associado).filter(Associado.id_associado == dados.id_associado_vinculado).first()
    if not vinculado:
        raise HTTPException(status_code=404, detail="O associado indicado como familiar não está cadastrado no sistema.")
    validar_codigo_em_catalogo(db, "grau_parentesco", dados.grau_parentesco, "Grau de parentesco")

    novo = DependenteFamiliar(
        id_pessoa_titular=titular.id_pessoa,
        id_pessoa_vinculada=vinculado.id_pessoa,
        grau_parentesco=dados.grau_parentesco
    )
    db.add(novo)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Esse vínculo familiar já foi cadastrado.")
    db.refresh(novo)
    return {"mensagem": "Vínculo familiar adicionado.", "id_dependente": novo.id_dependente}


@router.get("/api/pessoas/{id_pessoa_titular}/dependentes", summary="Listar dependentes de uma pessoa (v1.7)")
def listar_dependentes_pessoa(
    id_pessoa_titular: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_associados),
):
    if not db.query(Pessoa).filter(Pessoa.id_pessoa == id_pessoa_titular).first():
        raise HTTPException(status_code=404, detail="Pessoa titular não encontrada.")
    deps = db.query(DependenteFamiliar).filter(DependenteFamiliar.id_pessoa_titular == id_pessoa_titular).all()
    resultado = []
    for d in deps:
        vinculada = db.query(Pessoa).filter(Pessoa.id_pessoa == d.id_pessoa_vinculada).first()
        associado_vinculado = db.query(Associado).filter(Associado.id_pessoa == d.id_pessoa_vinculada).first()
        resultado.append({
            "id_dependente": d.id_dependente,
            "grau_parentesco": d.grau_parentesco,
            "id_pessoa_vinculada": d.id_pessoa_vinculada,
            "nome_completo": vinculada.nome_completo if vinculada else None,
            "data_nascimento": vinculada.data_nascimento.date().isoformat() if vinculada and vinculada.data_nascimento else None,
            "e_associado": associado_vinculado is not None,
        })
    return resultado


@router.post("/api/pessoas/{id_pessoa_titular}/dependentes", summary="Adicionar dependente (pessoa existente ou nova) - v1.7")
def criar_dependente_pessoa(
    id_pessoa_titular: int, dados: DependentePessoaCriar,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_associados),
):
    if not db.query(Pessoa).filter(Pessoa.id_pessoa == id_pessoa_titular).first():
        raise HTTPException(status_code=404, detail="Pessoa titular não encontrada.")
    validar_codigo_em_catalogo(db, "grau_parentesco", dados.grau_parentesco, "Grau de parentesco")

    if dados.id_pessoa_vinculada:
        vinculada = db.query(Pessoa).filter(Pessoa.id_pessoa == dados.id_pessoa_vinculada).first()
        if not vinculada:
            raise HTTPException(status_code=404, detail="Pessoa indicada como dependente não encontrada.")
        if vinculada.id_pessoa == id_pessoa_titular:
            raise HTTPException(status_code=400, detail="Uma pessoa não pode ser familiar de si mesma.")
    else:
        # Dependente que ainda não tem NENHUM cadastro no sistema (ex.: filho menor) - cria a
        # Pessoa agora, sem Papel nenhum ainda; se um dia ela virar associada, o cadastro já
        # existe, só ganha o Papel "associado" (mesma regra da v1.0), sem recadastro.
        vinculada = Pessoa(nome_completo=dados.nome_completo, data_nascimento=(
            datetime.combine(dados.data_nascimento, datetime.min.time()) if dados.data_nascimento else None
        ))
        db.add(vinculada)
        db.flush()

    novo = DependenteFamiliar(
        id_pessoa_titular=id_pessoa_titular, id_pessoa_vinculada=vinculada.id_pessoa,
        grau_parentesco=dados.grau_parentesco,
    )
    db.add(novo)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Esse vínculo familiar já foi cadastrado.")
    db.refresh(novo)
    return {"mensagem": "Dependente adicionado.", "id_dependente": novo.id_dependente, "id_pessoa_vinculada": vinculada.id_pessoa}


@router.put("/api/dependentes/{id_dependente}", summary="Editar grau de parentesco")
def editar_dependente(id_dependente: int, dados: DependenteAtualizar, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    dep = db.query(DependenteFamiliar).filter(DependenteFamiliar.id_dependente == id_dependente).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Vínculo familiar não encontrado.")
    validar_codigo_em_catalogo(db, "grau_parentesco", dados.grau_parentesco, "Grau de parentesco")
    dep.grau_parentesco = dados.grau_parentesco
    db.commit()
    registrar_auditoria(db, usuario, "dependentes_familiares", "UPDATE", id_registro_afetado=id_dependente, dados_depois={"grau_parentesco": dados.grau_parentesco})
    return {"mensagem": "Vínculo familiar atualizado."}


@router.delete("/api/dependentes/{id_dependente}", summary="Remover vínculo familiar")
def remover_dependente(id_dependente: int, db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    dep = db.query(DependenteFamiliar).filter(DependenteFamiliar.id_dependente == id_dependente).first()
    if not dep:
        raise HTTPException(status_code=404, detail="Vínculo familiar não encontrado.")
    db.delete(dep)
    db.commit()
    registrar_auditoria(db, usuario, "dependentes_familiares", "DELETE", id_registro_afetado=id_dependente)
    return {"mensagem": "Vínculo familiar removido."}

# ==========================================
# FOTO DO ASSOCIADO
# ==========================================
EXTENSOES_FOTO_PERMITIDAS = {".jpg", ".jpeg", ".png", ".webp"}
TAMANHO_MAXIMO_FOTO = 5 * 1024 * 1024


@router.post("/api/associados/{id_associado}/foto", summary="Enviar foto do associado")
async def enviar_foto_associado(id_associado: int, foto: UploadFile = File(...), db: Session = Depends(get_db), usuario: Usuario = Depends(_permissao_associados)):
    """v2.5.1 (achado 2026-09-15) - mesma correção de autenticação/auditoria do endpoint de
    edição acima."""
    associado = db.query(Associado).filter(Associado.id_associado == id_associado).first()
    if not associado:
        raise HTTPException(status_code=404, detail="Associado não encontrado.")

    extensao = os.path.splitext(foto.filename or "")[1].lower()
    if extensao not in EXTENSOES_FOTO_PERMITIDAS:
        raise HTTPException(status_code=400, detail="Formato de imagem não suportado. Use JPG, PNG ou WEBP.")

    conteudo = await foto.read()
    if len(conteudo) > TAMANHO_MAXIMO_FOTO:
        raise HTTPException(status_code=400, detail="Imagem muito grande (máximo 5MB).")

    # Nome aleatório (antes `fotos/{id}.jpg`, enumerável num diretório servido sem login) e gravado
    # pelo serviço de armazenamento (Blob em produção; o disco do contêiner é efêmero). A foto
    # antiga só é apagada DEPOIS de o banco apontar para a nova: falha no meio nunca deixa o
    # associado sem foto.
    foto_antiga = associado.foto
    associado.foto = await run_in_threadpool(armazenamento.salvar_novo, "fotos", extensao, conteudo)
    db.commit()
    armazenamento.remover_url(foto_antiga)
    registrar_auditoria(db, usuario, "associados", "FOTO_ATUALIZADA", id_registro_afetado=id_associado)
    return {"mensagem": "Foto atualizada com sucesso.", "foto": associado.foto}


# ==========================================
# CARTEIRINHA DIGITAL (v1.1) — QR assinado, verificação pública sem dado sensível.
# ==========================================
@router.get("/api/associados/{id_associado}/carteirinha", summary="A credencial (carteirinha) do associado: o código do QR, que vale sempre")
def gerar_carteirinha(id_associado: int, db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    # v5.4c: antes qualquer pessoa gerava uma carteirinha VÁLIDA (assinada) de qualquer associado, só com o número dele.
    # v9.5i: devolve o código da CREDENCIAL que vale (nasce na primeira vez), no mesmo formato de antes - quem usava o "token" (a portaria, o
    # credenciamento) continua funcionando; o QR não vence mais (decisão do Presidente, 14/11/2026)
    from app.services import credencial as credenciais

    associado = _associado_do_proprio_ou_de_quem_tem_permissao(db, usuario, id_associado)
    c = credenciais.atual(db, associado, usuario.id_usuario)
    db.commit()
    return {
        "token": c.codigo, "url_verificacao": f"/api/publico/credencial/{c.codigo}", "codigo": c.codigo,
        "pagina": f"{credenciais.CAMINHO_DA_PAGINA}{c.codigo}",
        "emitida_em": c.emitida_em.isoformat() if c.emitida_em else None,
    }


def _pessoa_da_carteirinha(db: Session, payload: dict) -> Pessoa:
    pessoa = db.query(Pessoa).filter(Pessoa.id_pessoa == payload["id_pessoa"]).first()
    if not pessoa:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada.")
    papel = db.query(Papel).filter(Papel.id_pessoa == pessoa.id_pessoa, Papel.tipo_papel == "associado", Papel.ativo == True).first()
    if not papel:
        raise HTTPException(status_code=404, detail="Papel de associado inativo ou não encontrado.")
    return pessoa


def _arquivo_da_foto(pessoa: Pessoa) -> Optional[tuple[str, str]]:
    """(pasta, nome) da foto do cadastro, só se for uma imagem que o sistema serve."""
    alvo = armazenamento.separar_url(pessoa.foto)
    if alvo is None or armazenamento.tipo_servido(alvo[1]) not in ("image/jpeg", "image/png", "image/webp"):
        return None
    return alvo


@router.get("/carteirinha/verificar/{token}/foto", summary="Foto da carteirinha digital, só enquanto o QR vale (público)")
def foto_da_carteirinha(token: str, db: Session = Depends(get_db)):
    # v9.5i: o código da credencial nova se confere só pela página nova (`/api/publico/credencial/{codigo}`), que responde igual para código que não
    # existe, substituído ou de quem saiu (achado da conferência independente: esta rota distinguia os casos); esta fica só para o QR ANTIGO (JWT),
    # até ele vencer
    from app.services.credencial import parece_credencial

    if parece_credencial(token):
        raise HTTPException(status_code=404, detail="Não encontrado.")
    payload = carteirinha.decodificar(db, token)
    pessoa = _pessoa_da_carteirinha(db, payload)
    alvo = _arquivo_da_foto(pessoa)
    try:
        conteudo = armazenamento.obter().ler(*alvo) if alvo else None
    except Exception:  # noqa: BLE001 - rede, permissão: quem pede a foto recebe um erro claro, não um 500 sem explicação
        armazenamento.LOG.exception("não foi possível ler a foto da carteirinha")
        raise HTTPException(status_code=502, detail="Não consegui ler a foto agora. Tente de novo em instantes.")
    if alvo is None or conteudo is None:
        raise HTTPException(status_code=404, detail="Foto não encontrada.")
    return Response(
        content=conteudo, media_type=armazenamento.tipo_servido(alvo[1]),
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/carteirinha/verificar/{token}", summary="Verificar carteirinha digital (público)")
def verificar_carteirinha(token: str, db: Session = Depends(get_db)):
    """Endpoint público de propósito (é o que a portaria/parceiro escaneia) - por isso devolve
    só o mínimo pra confirmar identidade visual (nome, foto, categoria, validade). Nunca CPF,
    telefone ou endereço, mesmo que o token seja válido. A foto NÃO é o endereço `/uploads/...` (aberto
    sem login e sem prazo): é uma rota que confere o QR a cada pedido (v5.7d), então a foto some junto com a validade."""
    # v9.5i: o código da credencial nova se confere só pela página nova (`/api/publico/credencial/{codigo}`), que responde igual para código que não
    # existe, substituído ou de quem saiu (achado da conferência independente: esta rota distinguia os casos); esta fica só para o QR ANTIGO (JWT),
    # até ele vencer
    from app.services.credencial import parece_credencial

    if parece_credencial(token):
        raise HTTPException(status_code=404, detail="Não encontrado.")
    payload = carteirinha.decodificar(db, token)
    pessoa = _pessoa_da_carteirinha(db, payload)
    associado = db.query(Associado).filter(Associado.id_pessoa == pessoa.id_pessoa).first()

    # v9.5i: a credencial nova não vence (exp vazio); o QR antigo mostra até quando vale
    validade = datetime.fromtimestamp(payload["exp"], tz=timezone.utc) if payload.get("exp") is not None else None
    return {
        "nome_completo": pessoa.nome_completo,
        "foto": f"/carteirinha/verificar/{token}/foto" if _arquivo_da_foto(pessoa) else None,
        "categoria": associado.status_arrolamento if associado else None,
        "valido_ate": validade.isoformat() if validade else None,
        "valido": validade is None or validade > datetime.now(timezone.utc),
    }


