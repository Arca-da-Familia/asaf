"""v3.0 (FASE 3) - fundamentos contábeis do módulo: partida dobrada real (todo lançamento é um
cabeçalho `LancamentoContabil` com N `PartidaContabil` de débito/crédito, sempre balanceado -
soma dos débitos = soma dos créditos, nunca confiar em entrada direta, ver
app/services/contabilidade.py), Exercício contábil com abertura/fechamento formal, valor
monetário sempre `Numeric`/`Decimal`, imutabilidade do lançamento (correção = estorno + novo
lançamento) e `AuditLog` em toda operação.

Corrige também a pendência crítica registrada pela v1.1 (2026-09-13): este router inteiro
(plano de contas, fornecedores, títulos, baixa de título, livro-caixa) nunca teve autenticação
nem auditoria - é o "item 0" que o cabeçalho da FASE 3 exige antes de qualquer v3.x. Segue o
mesmo padrão já usado em app/routers/conselho_fiscal.py (`exigir_permissao("financeiro")`,
`registrar_auditoria` em toda escrita).

As páginas HTML `/admin/...` que existiam aqui (protótipo pré-plano, com abas numeradas em vez
de módulo) foram removidas em 2026-09-15 - o painel único (painel.asaf.org.br, decisão congelada
4.1) é a única interface administrativa deste sistema daqui em diante. Só ficam as rotas
`/api/...` (e as de escrita sem prefixo, mantidas por compatibilidade de URL) que o painel
consome."""
import os
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.models.associados import Associado
from app.models.eventos import Evento
from app.models.pessoas import Pessoa
from app.models.projetos import ProjetoEvento
from app.models.financeiro import (
    CampanhaDescontoAntecipado, CentroDeCusto, ContaFinanceira, CreditoAssociado, Exercicio,
    IsencaoContribuicao, LancamentoContabil, NegociacaoDivida, PartidaContabil, PlanoDeContas,
    PlanoDeContribuicao, Fornecedor, TituloFinanceiro, ValorPlanoContribuicao,
)
from app.schemas.financeiro import (
    AplicarCreditoRequest, CampanhaDescontoAntecipadoCriar, CentroDeCustoCriar, ContaFinanceiraCriar,
    EstornoCriar, ExercicioAbrir, GerarCobrancaBlocoRequest, GerarCobrancasRequest, IsencaoCriar,
    NegociacaoDividaCriar, PlanoContaCriar, PlanoDeContribuicaoCriar, ReajusteCriar, FornecedorCriar,
    TituloCriar, SaidaRegistrar, TransferenciaCriar,
)
from app.schemas.titulos import BaixarTituloComChave, EntradaRegistrar, NotaFiscalAnexar, SaidaRegistrarComChave, TituloNovo
from app.security import exigir_alguma_permissao, exigir_permissao
from app.services import armazenamento, auditoria_financeira, cpf_protegido, conciliacao, contabilidade, contribuicoes, estorno, lancamento_tardio, negociacao, pix as pix_service
from app.services import titulos as titulos_service
from app.services.busca import numero_que_cabe_no_banco
from app.services.categoria_associado import recalcular_categoria_associado
from app.services.documentos_institucionais import EXTENSOES_DO_ORIGINAL
from app.services.formato import reais

router = APIRouter()
_permissao_financeiro = exigir_permissao("financeiro")
# v5.7e: quem audita (Conselho Fiscal) LÊ o plano de contas (a tela de auditoria o usa); cadastrar e editar continuam só de quem opera
_permissao_leitura_financeira = exigir_alguma_permissao("financeiro", "financeiro_auditar")


def _ip_origem(request: Request) -> str:
    return request.client.host if request.client else None


# ==========================================
# EXERCÍCIO CONTÁBIL
# ==========================================
@router.get("/api/exercicios/", summary="Listar Exercícios Contábeis")
def listar_exercicios(db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    exercicios = db.query(Exercicio).order_by(Exercicio.ano.desc()).all()
    return [
        {
            "id_exercicio": e.id_exercicio, "ano": e.ano, "status": e.status,
            "data_abertura": e.data_abertura, "data_fechamento": e.data_fechamento,
        }
        for e in exercicios
    ]


@router.post("/api/exercicios/", summary="Abrir Exercício Contábil")
def abrir_exercicio(dados: ExercicioAbrir, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    # na virada do ano os dois ficam abertos juntos: o que está terminando (ainda recebe o que é dele) e o novo. Nunca mais que dois, nunca anos separados.
    abertos = [ano for (ano,) in db.query(Exercicio.ano).filter(Exercicio.status == "Aberto").order_by(Exercicio.ano).all()]
    if len(abertos) >= 2:
        raise HTTPException(status_code=400, detail=f"Já existem dois exercícios abertos ({abertos[0]} e {abertos[-1]}). Feche o mais antigo antes de abrir outro.")
    if abertos and abs(abertos[0] - dados.ano) > 1:
        raise HTTPException(status_code=400, detail=f"Já existe um exercício aberto ({abertos[0]}). Junto com ele só pode ficar aberto o ano vizinho, na virada do ano.")
    if db.query(Exercicio).filter(Exercicio.ano == dados.ano).first():
        raise HTTPException(status_code=400, detail="Já existe um exercício cadastrado para este ano.")
    exercicio = Exercicio(ano=dados.ano, status="Aberto", id_usuario_abertura=usuario.id_usuario)
    db.add(exercicio)
    db.commit()
    db.refresh(exercicio)
    registrar_auditoria(
        db, usuario, "exercicios_contabeis", "ABERTURA", id_registro_afetado=exercicio.id_exercicio,
        dados_depois={"ano": exercicio.ano}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Exercício aberto.", "id_exercicio": exercicio.id_exercicio}


@router.post("/api/exercicios/{id_exercicio}/fechar", summary="Fechar Exercício Contábil")
def fechar_exercicio(id_exercicio: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    exercicio = db.query(Exercicio).filter(Exercicio.id_exercicio == id_exercicio).with_for_update(key_share=True).first()  # espera quem está lançando nele
    if not exercicio:
        raise HTTPException(status_code=404, detail="Exercício não encontrado.")
    if exercicio.status != "Aberto":
        raise HTTPException(status_code=400, detail="Este exercício já está fechado.")
    from datetime import datetime
    exercicio.status = "Fechado"
    exercicio.data_fechamento = datetime.utcnow()
    exercicio.id_usuario_fechamento = usuario.id_usuario
    db.commit()
    registrar_auditoria(
        db, usuario, "exercicios_contabeis", "FECHAMENTO", id_registro_afetado=exercicio.id_exercicio,
        dados_depois={"ano": exercicio.ano}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Exercício fechado."}


# ==========================================
# PLANO DE CONTAS
# ==========================================
def _validar_pai(db: Session, codigo_contabil_pai: str, codigo_contabil_propria: str = None) -> None:
    if codigo_contabil_pai is None:
        return
    if codigo_contabil_pai == codigo_contabil_propria:
        raise HTTPException(status_code=400, detail="Uma conta não pode ser pai de si mesma.")
    if not db.query(PlanoDeContas).filter(PlanoDeContas.codigo_contabil == codigo_contabil_pai).first():
        raise HTTPException(status_code=404, detail=f"Conta pai '{codigo_contabil_pai}' não encontrada.")
    # sobe a cadeia de pais: se passar pela própria conta, o pai escolhido é neta/filha dela (A filha de B filha de A) - um laço que o plano não pode ter
    if codigo_contabil_propria is not None:
        visitados = set()
        atual = codigo_contabil_pai
        while atual is not None and atual not in visitados:
            if atual == codigo_contabil_propria:
                raise HTTPException(status_code=400, detail="Essa conta pai é descendente desta conta - o plano não pode ter uma conta dentro dela mesma.")
            visitados.add(atual)
            pai = db.query(PlanoDeContas.codigo_contabil_pai).filter(PlanoDeContas.codigo_contabil == atual).first()
            atual = pai[0] if pai else None


@router.get("/api/plano-contas/", summary="Listar Plano de Contas")
def listar_plano_contas(db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira)):
    contas = db.query(PlanoDeContas).order_by(PlanoDeContas.codigo_contabil).all()
    codigos_com_filha = {c.codigo_contabil_pai for c in contas if c.codigo_contabil_pai}
    return [
        {
            "id_conta": c.id_conta, "codigo_contabil": c.codigo_contabil, "descricao_conta": c.descricao_conta,
            "tipo": c.tipo, "codigo_contabil_pai": c.codigo_contabil_pai,
            "sintetica": c.codigo_contabil in codigos_com_filha,
        }
        for c in contas
    ]


@router.post("/plano-contas/", summary="Cadastrar Plano de Contas")
def cadastrar_plano_contas(dados: PlanoContaCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    contabilidade.natureza_da_conta(dados.tipo)  # 400 se o tipo não for um dos cinco tipos contábeis reais
    _validar_pai(db, dados.codigo_contabil_pai)
    nova_conta = PlanoDeContas(
        codigo_contabil=dados.codigo_contabil, descricao_conta=dados.descricao_conta, tipo=dados.tipo,
        codigo_contabil_pai=dados.codigo_contabil_pai,
    )
    db.add(nova_conta)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe uma conta com esse código contábil.")
    db.refresh(nova_conta)
    registrar_auditoria(
        db, usuario, "plano_de_contas", "CREATE", id_registro_afetado=nova_conta.id_conta,
        dados_depois={
            "codigo_contabil": nova_conta.codigo_contabil, "descricao_conta": nova_conta.descricao_conta,
            "tipo": nova_conta.tipo, "codigo_contabil_pai": nova_conta.codigo_contabil_pai,
        },
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Conta contábil cadastrada.", "id_conta": nova_conta.id_conta}


@router.put("/api/plano-contas/{id_conta}", summary="Editar Plano de Contas")
def editar_plano_contas(id_conta: int, dados: PlanoContaCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == id_conta).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
    contabilidade.natureza_da_conta(dados.tipo)  # 400 se o tipo não for um dos cinco tipos contábeis reais
    _validar_pai(db, dados.codigo_contabil_pai, codigo_contabil_propria=conta.codigo_contabil)
    if dados.codigo_contabil != conta.codigo_contabil and db.query(PlanoDeContas.id_conta).filter(PlanoDeContas.codigo_contabil == dados.codigo_contabil).first():
        raise HTTPException(status_code=400, detail="Já existe uma conta com esse código contábil.")
    if dados.codigo_contabil != conta.codigo_contabil and db.query(PlanoDeContas.id_conta).filter(PlanoDeContas.codigo_contabil_pai == conta.codigo_contabil).first():
        raise HTTPException(status_code=400, detail="Esta conta tem contas filhas - mudar o código a desligaria delas. Realoque as filhas antes de mudar o código.")
    if dados.tipo != conta.tipo and db.query(PartidaContabil.id_partida).filter(PartidaContabil.id_conta == id_conta).first():
        raise HTTPException(status_code=400, detail="Esta conta já tem movimento no razão contábil - mudar o tipo mudaria a natureza dos saldos já lançados.")
    dados_antes = {"codigo_contabil": conta.codigo_contabil, "descricao_conta": conta.descricao_conta, "tipo": conta.tipo, "codigo_contabil_pai": conta.codigo_contabil_pai}
    conta.codigo_contabil = dados.codigo_contabil
    conta.descricao_conta = dados.descricao_conta
    conta.tipo = dados.tipo
    conta.codigo_contabil_pai = dados.codigo_contabil_pai
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe uma conta com esse código contábil.")
    registrar_auditoria(
        db, usuario, "plano_de_contas", "UPDATE", id_registro_afetado=conta.id_conta,
        dados_antes=dados_antes,
        dados_depois={"codigo_contabil": conta.codigo_contabil, "descricao_conta": conta.descricao_conta, "tipo": conta.tipo, "codigo_contabil_pai": conta.codigo_contabil_pai},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Conta contábil atualizada."}


@router.delete("/api/plano-contas/{id_conta}", summary="Excluir Plano de Contas")
def excluir_plano_contas(id_conta: int, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.1 - bloqueio de exclusão de conta com movimento: nunca se apaga uma conta que já
    recebeu lançamento, título, ou que é uma `ContaFinanceira`/conta pai de outra - a única
    correção possível pra conta com movimento é estorno + reclassificação, nunca remoção."""
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == id_conta).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
    if db.query(PlanoDeContas.id_conta).filter(PlanoDeContas.codigo_contabil_pai == conta.codigo_contabil).first():
        raise HTTPException(status_code=400, detail="Esta conta tem contas filhas - remova ou realoque as filhas antes de excluir.")
    if db.query(PartidaContabil.id_partida).filter(PartidaContabil.id_conta == id_conta).first():
        raise HTTPException(status_code=400, detail="Esta conta já tem movimento no razão contábil e não pode ser excluída.")
    if db.query(TituloFinanceiro.id_titulo).filter(TituloFinanceiro.id_conta_contabil == id_conta).first():
        raise HTTPException(status_code=400, detail="Esta conta está referenciada por título financeiro e não pode ser excluída.")
    if db.query(ContaFinanceira.id_conta_financeira).filter(ContaFinanceira.id_conta == id_conta).first():
        raise HTTPException(status_code=400, detail="Esta conta é uma Conta Financeira cadastrada - remova o cadastro de Conta Financeira antes.")
    dados_antes = {"codigo_contabil": conta.codigo_contabil, "descricao_conta": conta.descricao_conta, "tipo": conta.tipo}
    db.delete(conta)
    try:
        db.commit()
    except IntegrityError:
        # orçamento, reserva, conta recorrente, alçada, solicitação de compra, campanha... também apontam para a conta: o banco não deixa e a resposta é clara
        db.rollback()
        raise HTTPException(status_code=400, detail="Esta conta é usada por orçamento, reserva, conta recorrente, compra ou outro cadastro e não pode ser excluída.")
    registrar_auditoria(
        db, usuario, "plano_de_contas", "DELETE", id_registro_afetado=id_conta,
        dados_antes=dados_antes, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Conta contábil excluída."}


# ==========================================
# CENTROS DE CUSTO
# ==========================================
@router.get("/api/centros-custo/", summary="Listar Centros de Custo")
def listar_centros_custo(db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    centros = db.query(CentroDeCusto).order_by(CentroDeCusto.codigo).all()
    # v9.3w (a tela dizia "Projeto #12" e "Evento #5"): o nome do projeto e o título do evento, para a tela mostrar quem é (campos novos; os números ficam)
    ids_projetos = {c.id_projeto for c in centros if c.id_projeto is not None}
    ids_eventos = {c.id_evento for c in centros if c.id_evento is not None}
    nomes_projetos = dict(
        db.query(ProjetoEvento.id_projeto, ProjetoEvento.nome_projeto).filter(ProjetoEvento.id_projeto.in_(ids_projetos)).all()
    ) if ids_projetos else {}
    titulos_eventos = dict(db.query(Evento.id_evento, Evento.titulo).filter(Evento.id_evento.in_(ids_eventos)).all()) if ids_eventos else {}
    return [
        {
            "id_centro_custo": c.id_centro_custo, "codigo": c.codigo, "nome": c.nome, "id_projeto": c.id_projeto, "id_evento": c.id_evento, "ativo": c.ativo,
            "saldo_restrito": c.saldo_restrito, "nome_projeto": nomes_projetos.get(c.id_projeto), "titulo_evento": titulos_eventos.get(c.id_evento),
        }
        for c in centros
    ]


@router.post("/api/centros-custo/", summary="Cadastrar Centro de Custo")
def cadastrar_centro_custo(dados: CentroDeCustoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    novo = CentroDeCusto(codigo=dados.codigo, nome=dados.nome, id_projeto=dados.id_projeto, id_evento=dados.id_evento)
    db.add(novo)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe um centro de custo com esse código.")
    db.refresh(novo)
    registrar_auditoria(
        db, usuario, "centros_de_custo", "CREATE", id_registro_afetado=novo.id_centro_custo,
        dados_depois={"codigo": novo.codigo, "nome": novo.nome, "id_projeto": novo.id_projeto},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Centro de custo cadastrado.", "id_centro_custo": novo.id_centro_custo}


@router.put("/api/centros-custo/{id_centro_custo}/ativo", summary="Ativar/Inativar Centro de Custo")
def alternar_centro_custo(id_centro_custo: int, ativo: bool, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    centro = db.query(CentroDeCusto).filter(CentroDeCusto.id_centro_custo == id_centro_custo).first()
    if not centro:
        raise HTTPException(status_code=404, detail="Centro de custo não encontrado.")
    dados_antes = {"ativo": centro.ativo}
    centro.ativo = ativo
    db.commit()
    registrar_auditoria(
        db, usuario, "centros_de_custo", "UPDATE", id_registro_afetado=centro.id_centro_custo,
        dados_antes=dados_antes, dados_depois={"ativo": centro.ativo}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Centro de custo atualizado."}


# ==========================================
# CONTAS FINANCEIRAS (Caixa/Banco)
# ==========================================
@router.get("/api/contas-financeiras/", summary="Listar Contas Financeiras (com saldo)")
def listar_contas_financeiras(db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira)):
    contas_financeiras = db.query(ContaFinanceira).order_by(ContaFinanceira.id_conta_financeira).all()
    planos = {c.id_conta: c for c in db.query(PlanoDeContas).all()}
    saldos = contabilidade.saldos_das_contas(db, [cf.id_conta for cf in contas_financeiras])
    resultado = []
    for cf in contas_financeiras:
        plano = planos.get(cf.id_conta)
        resultado.append({
            "id_conta_financeira": cf.id_conta_financeira,
            "id_conta": cf.id_conta,
            "codigo_contabil": plano.codigo_contabil if plano else None,
            "descricao_conta": plano.descricao_conta if plano else None,
            "tipo_conta_financeira": cf.tipo_conta_financeira,
            "banco": cf.banco, "agencia": cf.agencia, "numero_conta": cf.numero_conta,
            "ativo": cf.ativo,
            "saldo": saldos[cf.id_conta],
        })
    return resultado


@router.post("/api/contas-financeiras/", summary="Cadastrar Conta Financeira")
def cadastrar_conta_financeira(dados: ContaFinanceiraCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
    contabilidade.exigir_tipo_conta(conta, ["Ativo"], "Uma Conta Financeira")
    nova = ContaFinanceira(
        id_conta=dados.id_conta, tipo_conta_financeira=dados.tipo_conta_financeira,
        banco=dados.banco, agencia=dados.agencia, numero_conta=dados.numero_conta,
    )
    db.add(nova)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Esta conta contábil já é uma Conta Financeira.")
    db.refresh(nova)
    registrar_auditoria(
        db, usuario, "contas_financeiras", "CREATE", id_registro_afetado=nova.id_conta_financeira,
        dados_depois={"id_conta": nova.id_conta, "tipo_conta_financeira": nova.tipo_conta_financeira},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Conta financeira cadastrada.", "id_conta_financeira": nova.id_conta_financeira}


# ==========================================
# COMPROVANTES (anexo de lançamento/baixa/transferência)
# ==========================================
_TAMANHO_MAXIMO_COMPROVANTE = 15 * 1024 * 1024


def _tipo_do_comprovante(conteudo: bytes) -> str:
    """A extensão pelo começo do arquivo, e não pelo nome: o que se guarda tem de abrir quando a tesouraria e o Conselho Fiscal forem conferir. No PDF, há
    emissores que põem algo antes do cabeçalho, e os leitores o procuram no primeiro 1 KB."""
    if not conteudo:
        raise HTTPException(status_code=400, detail="O arquivo está vazio. Escolha outro arquivo.")
    for extensao, assinatura in EXTENSOES_DO_ORIGINAL.items():
        if conteudo.startswith(assinatura) or (extensao == ".pdf" and assinatura in conteudo[:1024]):
            return extensao
    raise HTTPException(status_code=400, detail="Este arquivo não é um PDF, JPG ou PNG de verdade. Abra o arquivo para conferir e envie de novo.")


@router.post("/api/comprovantes/", summary="Enviar comprovante financeiro")
async def enviar_comprovante(request: Request, arquivo: UploadFile = File(...), db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    if os.path.splitext(arquivo.filename or "")[1].lower() not in EXTENSOES_DO_ORIGINAL:
        raise HTTPException(status_code=400, detail="Formato não suportado. Use PDF, JPG ou PNG.")
    conteudo = await arquivo.read()
    if len(conteudo) > _TAMANHO_MAXIMO_COMPROVANTE:
        raise HTTPException(status_code=400, detail="Arquivo muito grande (máximo 15MB).")
    # Gravado pelo serviço de armazenamento (Blob em produção; o disco do contêiner é efêmero).
    caminho = await run_in_threadpool(armazenamento.salvar_novo, "comprovantes", _tipo_do_comprovante(conteudo), conteudo)
    registrar_auditoria(
        db, usuario, "comprovantes_financeiros", "UPLOAD",
        dados_depois={"comprovante": caminho}, ip_origem=_ip_origem(request),
    )
    return {"comprovante": caminho}


# ==========================================
# FORNECEDORES
# ==========================================
@router.get("/api/fornecedores/", summary="Listar Fornecedores")
def listar_fornecedores(db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    fornecedores = db.query(Fornecedor).order_by(Fornecedor.razao_social).all()
    return [
        {
            "id_fornecedor": f.id_fornecedor, "razao_social": f.razao_social,
            # v7.3a: o fornecedor pessoa física pode ter o CPF neste campo: ele sai escondido (o CNPJ fica)
            "cnpj": cpf_protegido.mascarar(f.cnpj),
            "categoria_servico": f.categoria_servico, "telefone": f.telefone,
            "situacao_cadastral": f.situacao_cadastral,
            "data_ultima_validacao_cadastral": f.data_ultima_validacao_cadastral,
        }
        for f in fornecedores
    ]


@router.post("/fornecedores/", summary="Cadastrar Fornecedor")
def cadastrar_fornecedor(dados: FornecedorCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    novo_fornecedor = Fornecedor(razao_social=dados.razao_social, cnpj=dados.cnpj, categoria_servico=dados.categoria_servico, telefone=dados.telefone)
    db.add(novo_fornecedor)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe um fornecedor com esse CNPJ.")
    db.refresh(novo_fornecedor)
    registrar_auditoria(
        db, usuario, "fornecedores", "CREATE", id_registro_afetado=novo_fornecedor.id_fornecedor,
        dados_depois={"razao_social": novo_fornecedor.razao_social, "cnpj": novo_fornecedor.cnpj},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Fornecedor cadastrado.", "id_fornecedor": novo_fornecedor.id_fornecedor}


@router.put("/api/fornecedores/{id_fornecedor}", summary="Editar Fornecedor")
def editar_fornecedor(id_fornecedor: int, dados: FornecedorCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    fornecedor = db.query(Fornecedor).filter(Fornecedor.id_fornecedor == id_fornecedor).first()
    if not fornecedor:
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado.")
    dados_antes = {"razao_social": fornecedor.razao_social, "cnpj": fornecedor.cnpj, "categoria_servico": fornecedor.categoria_servico, "telefone": fornecedor.telefone}
    fornecedor.razao_social = dados.razao_social
    fornecedor.cnpj = dados.cnpj
    fornecedor.categoria_servico = dados.categoria_servico
    fornecedor.telefone = dados.telefone
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Já existe um fornecedor com esse CNPJ.")
    registrar_auditoria(
        db, usuario, "fornecedores", "UPDATE", id_registro_afetado=fornecedor.id_fornecedor,
        dados_antes=dados_antes,
        dados_depois={"razao_social": fornecedor.razao_social, "cnpj": fornecedor.cnpj, "categoria_servico": fornecedor.categoria_servico, "telefone": fornecedor.telefone},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Fornecedor atualizado."}


# ==========================================
# TÍTULOS FINANCEIROS (contas a pagar/receber)
# ==========================================
def _consulta_de_titulos(
    db: Session, *, status: Optional[str], tipo_titulo: Optional[str], mes: Optional[str], data_de: Optional[date],
    data_ate: Optional[date], busca: Optional[str], id_conta_contabil: Optional[int],
):
    """Os filtros da tela de Títulos (entradas e saídas): situação, tipo, **mês de vencimento** (AAAA-MM), intervalo de datas, categoria (a
    conta contábil) e texto (descrição, nome do associado ou razão social do fornecedor). Usado pela lista e pelo resumo, para os dois
    sempre falarem do mesmo conjunto."""
    consulta = db.query(TituloFinanceiro)
    if status:
        consulta = consulta.filter(TituloFinanceiro.status == status)
    if tipo_titulo:
        consulta = consulta.filter(TituloFinanceiro.tipo_titulo == tipo_titulo)
    if id_conta_contabil:
        consulta = consulta.filter(TituloFinanceiro.id_conta_contabil == id_conta_contabil)
    if mes:
        try:
            ano, numero_do_mes = int(mes[:4]), int(mes[5:7])
            if len(mes) != 7 or mes[4] != "-" or not (1 <= numero_do_mes <= 12):
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=400, detail="Mês inválido - use o formato AAAA-MM.")
        inicio = datetime(ano, numero_do_mes, 1)
        fim = datetime(ano + (1 if numero_do_mes == 12 else 0), 1 if numero_do_mes == 12 else numero_do_mes + 1, 1)
        consulta = consulta.filter(TituloFinanceiro.data_vencimento >= inicio, TituloFinanceiro.data_vencimento < fim)
    if data_de:
        consulta = consulta.filter(TituloFinanceiro.data_vencimento >= datetime(data_de.year, data_de.month, data_de.day))
    if data_ate:
        consulta = consulta.filter(TituloFinanceiro.data_vencimento < datetime(data_ate.year, data_ate.month, data_ate.day) + timedelta(days=1))
    if busca and busca.strip():
        termo = f"%{busca.strip()}%"
        ids_associados = db.query(Associado.id_associado).join(Pessoa, Associado.id_pessoa == Pessoa.id_pessoa).filter(Pessoa.nome_completo.ilike(termo))
        ids_fornecedores = db.query(Fornecedor.id_fornecedor).filter(Fornecedor.razao_social.ilike(termo))
        consulta = consulta.filter(or_(
            TituloFinanceiro.descricao.ilike(termo), TituloFinanceiro.id_associado.in_(ids_associados), TituloFinanceiro.id_fornecedor.in_(ids_fornecedores),
        ))
    return consulta


@router.get("/api/titulos/resumo", summary="Totais dos títulos que passam nos mesmos filtros da lista (quantidade e somas)")
def resumo_dos_titulos(
    status: Optional[str] = None, tipo_titulo: Optional[str] = None, mes: Optional[str] = None, data_de: Optional[date] = None,
    data_ate: Optional[date] = None, busca: Optional[str] = None, id_conta_contabil: Optional[int] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro),
):
    base = _consulta_de_titulos(
        db, status=status, tipo_titulo=tipo_titulo, mes=mes, data_de=data_de, data_ate=data_ate, busca=busca, id_conta_contabil=id_conta_contabil,
    ).subquery()
    total, soma_original, soma_saldo = db.query(
        func.count(), func.coalesce(func.sum(base.c.valor_original), 0), func.coalesce(func.sum(base.c.saldo_devedor), 0),
    ).select_from(base).one()
    return {"total": total, "soma_original": soma_original, "soma_saldo": soma_saldo}


@router.get("/api/titulos/", summary="Listar Títulos Financeiros (com filtros e, se `pagina` vier, paginados)")
def listar_titulos(
    status: Optional[str] = None, tipo_titulo: Optional[str] = None, mes: Optional[str] = None, data_de: Optional[date] = None,
    data_ate: Optional[date] = None, busca: Optional[str] = None, id_conta_contabil: Optional[int] = None,
    pagina: Optional[int] = None, por_pagina: int = 50,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro),
):
    if pagina is not None and pagina < 1:
        raise HTTPException(status_code=400, detail="A página começa em 1.")
    if not (1 <= por_pagina <= 200):
        raise HTTPException(status_code=400, detail="Informe de 1 a 200 títulos por página.")
    consulta = _consulta_de_titulos(
        db, status=status, tipo_titulo=tipo_titulo, mes=mes, data_de=data_de, data_ate=data_ate, busca=busca, id_conta_contabil=id_conta_contabil,
    )
    com_periodo = bool(mes or data_de or data_ate)
    if pagina is not None and not com_periodo:
        # sem período escolhido, a lista paginada mostra primeiro o que foi lançado por último; com período, é por vencimento
        consulta = consulta.order_by(TituloFinanceiro.id_titulo.desc())
    else:
        consulta = consulta.order_by(TituloFinanceiro.data_vencimento, TituloFinanceiro.id_titulo)
    if pagina is not None:
        consulta = consulta.offset((pagina - 1) * por_pagina).limit(por_pagina)
    titulos = consulta.all()

    # v9.2b: só os nomes que ESTA página mostra, numa consulta cada (antes: todos os associados, contas e fornecedores a cada pedido, e o nome de cada
    # associado buscado um por um - 2,9 s no p95 na homologação, medido pelo robô v9.2b-01)
    ids_contas = {t.id_conta_contabil for t in titulos if t.id_conta_contabil}
    ids_associados = {t.id_associado for t in titulos if t.id_associado}
    ids_fornecedores = {t.id_fornecedor for t in titulos if t.id_fornecedor}
    contas = dict(db.query(PlanoDeContas.id_conta, PlanoDeContas.descricao_conta).filter(PlanoDeContas.id_conta.in_(ids_contas)).all()) if ids_contas else {}
    nomes_associados = dict(
        db.query(Associado.id_associado, Pessoa.nome_completo).join(Pessoa, Associado.id_pessoa == Pessoa.id_pessoa)
        .filter(Associado.id_associado.in_(ids_associados)).all()
    ) if ids_associados else {}
    nomes_fornecedores = dict(
        db.query(Fornecedor.id_fornecedor, Fornecedor.razao_social).filter(Fornecedor.id_fornecedor.in_(ids_fornecedores)).all()
    ) if ids_fornecedores else {}

    # v9.6d: "em atraso" no dia de Belém, a mesma regra de GET /api/financeiro/pendencias
    hoje = lancamento_tardio.hoje_da_associacao(db)
    resultado = []
    for t in titulos:
        beneficiario = None
        if t.id_associado and t.id_associado in nomes_associados:
            beneficiario = nomes_associados[t.id_associado]
        elif t.id_fornecedor and t.id_fornecedor in nomes_fornecedores:
            beneficiario = nomes_fornecedores[t.id_fornecedor]
        resultado.append({
            "id_titulo": t.id_titulo,
            "tipo_titulo": t.tipo_titulo,
            "id_associado": t.id_associado,
            "id_fornecedor": t.id_fornecedor,
            "descricao": t.descricao,
            "conta_contabil": contas.get(t.id_conta_contabil, ""),
            "beneficiario": beneficiario or "-",
            "valor_original": t.valor_original,
            "saldo_devedor": t.saldo_devedor,
            "data_vencimento": t.data_vencimento.date().isoformat() if t.data_vencimento else None,
            "status": t.status,
            "em_atraso": titulos_service.em_atraso(t, hoje),
            "nota_fiscal": t.nota_fiscal,
            "competencia": t.competencia,
            "competencia_fim": t.competencia_fim,
            "id_negociacao_origem": t.id_negociacao_origem,
            "id_negociacao_parcela": t.id_negociacao_parcela,
        })
    return resultado


_TIPO_CONTA_POR_TIPO_TITULO = {"A Pagar": "Despesa", "A Receber": "Receita"}


@router.post("/titulos/", summary="Lançar Título Financeiro")
def lancar_titulo(dados: TituloCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
    tipo_conta_esperado = _TIPO_CONTA_POR_TIPO_TITULO.get(dados.tipo_titulo)
    if tipo_conta_esperado is None:
        raise HTTPException(status_code=400, detail="tipo_titulo precisa ser 'A Pagar' ou 'A Receber'.")
    contabilidade.exigir_tipo_conta(conta, [tipo_conta_esperado], "A conta contábil de um título")
    if dados.id_associado and not db.query(Associado).filter(Associado.id_associado == dados.id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if dados.id_fornecedor and not db.query(Fornecedor).filter(Fornecedor.id_fornecedor == dados.id_fornecedor).first():
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado.")

    novo_titulo = TituloFinanceiro(
        tipo_titulo=dados.tipo_titulo, id_conta_contabil=dados.id_conta_contabil,
        id_associado=dados.id_associado, id_fornecedor=dados.id_fornecedor,
        descricao=dados.descricao, valor_original=dados.valor_original,
        saldo_devedor=dados.valor_original, data_vencimento=dados.data_vencimento
    )
    db.add(novo_titulo)
    db.commit()
    db.refresh(novo_titulo)
    registrar_auditoria(
        db, usuario, "titulos_financeiros", "CREATE", id_registro_afetado=novo_titulo.id_titulo,
        dados_depois={"tipo_titulo": novo_titulo.tipo_titulo, "descricao": novo_titulo.descricao, "valor_original": str(novo_titulo.valor_original)},
        ip_origem=_ip_origem(request),
    )
    if novo_titulo.id_associado:
        # v1.1 - novo título pode já nascer vencido (lançamento retroativo); recalcula na hora
        # em vez de esperar o próximo evento.
        recalcular_categoria_associado(db, novo_titulo.id_associado)
    return {"mensagem": "Título registrado.", "id_titulo": novo_titulo.id_titulo}


# ==========================================
# v9.6d - TÍTULOS: o título novo com a chave de envio, a página do título e a entrada que já aconteceu (escolhas do Presidente na rodada 7 do
# Financeiro: `fin-titulos`, `fin-baixa`, `fin-novo-titulo`). As regras moram em app/services/titulos.py.
# ==========================================
def _conferir_associado_e_fornecedor(db: Session, id_associado: Optional[int], id_fornecedor: Optional[int]) -> None:
    if id_associado and not db.query(Associado).filter(Associado.id_associado == id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if id_fornecedor and not db.query(Fornecedor).filter(Fornecedor.id_fornecedor == id_fornecedor).first():
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado.")


@router.post("/api/titulos/", summary="Lançar título financeiro (o par, com /api, de POST /titulos/; com a chave de envio contra o clique duplo)")
def lancar_titulo_novo(dados: TituloNovo, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    with titulos_service.envio_unico(db, usuario, dados.chave_idempotencia):
        conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil).first()
        if not conta:
            raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
        tipo_conta_esperado = _TIPO_CONTA_POR_TIPO_TITULO.get(dados.tipo_titulo)
        if tipo_conta_esperado is None:
            raise HTTPException(status_code=400, detail="O tipo do título precisa ser 'A Pagar' ou 'A Receber'.")
        contabilidade.exigir_tipo_conta(conta, [tipo_conta_esperado], "A conta contábil de um título")
        # a baixa lança na conta do título: uma conta sintética só seria recusada lá na frente, então já recusa aqui
        contabilidade.exigir_conta_analitica(db, conta.id_conta)
        _conferir_associado_e_fornecedor(db, dados.id_associado, dados.id_fornecedor)
        titulo = TituloFinanceiro(
            tipo_titulo=dados.tipo_titulo, id_conta_contabil=dados.id_conta_contabil, id_associado=dados.id_associado, id_fornecedor=dados.id_fornecedor,
            descricao=dados.descricao, valor_original=dados.valor_original, saldo_devedor=dados.valor_original,
            data_vencimento=dados.data_vencimento.replace(tzinfo=None),
        )
        try:
            db.add(titulo)
            db.flush()
            depois = {"tipo_titulo": titulo.tipo_titulo, "descricao": titulo.descricao, "valor_original": str(titulo.valor_original)}
            if dados.chave_idempotencia:
                depois["chave_idempotencia"] = dados.chave_idempotencia
            # o título e a sua entrada na Auditoria (com a chave) gravam juntos: o envio repetido sempre encontra a chave do primeiro
            registrar_auditoria(
                db, usuario, "titulos_financeiros", "CREATE", id_registro_afetado=titulo.id_titulo, dados_depois=depois,
                ip_origem=_ip_origem(request), confirmar=False,
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
    if titulo.id_associado:
        # v1.1 - o título pode já nascer vencido (lançamento retroativo); recalcula na hora
        recalcular_categoria_associado(db, titulo.id_associado)
    return {"mensagem": "Título registrado.", "id_titulo": titulo.id_titulo}


@router.get("/api/titulos/{id_titulo}", summary="A página do título: dados, de quem, categoria, origem, baixas, nota fiscal, Auditoria do Conselho e perguntas")
def obter_titulo(id_titulo: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")
    return titulos_service.detalhar_titulo(db, titulo)


@router.post("/api/titulos/{id_titulo}/nota-fiscal", summary="Anexar a nota fiscal a um título já lançado (uma vez só)")
def anexar_nota_fiscal(id_titulo: int, dados: NotaFiscalAnexar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    titulo = titulos_service.titulo_travado(db, id_titulo)
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")
    if titulo.nota_fiscal == dados.nota_fiscal:  # o mesmo envio que chegou de novo
        return {"mensagem": "Nota fiscal anexada.", "nota_fiscal": titulo.nota_fiscal}
    if titulo.nota_fiscal:
        raise HTTPException(status_code=409, detail="Este título já tem a nota fiscal.")
    auditoria_financeira.exigir_titulo_destravado(db, id_titulo, "anexar a nota fiscal")
    _exigir_anexo_enviado(dados.nota_fiscal, "nota fiscal")
    titulo.nota_fiscal = dados.nota_fiscal
    registrar_auditoria(
        db, usuario, "titulos_financeiros", lancamento_tardio.ACAO_ANEXAR_NOTA, id_registro_afetado=id_titulo,
        dados_depois={"nota_fiscal": dados.nota_fiscal}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Nota fiscal anexada.", "nota_fiscal": dados.nota_fiscal}


@router.post("/api/entradas/registrar", summary="Registrar uma entrada que já aconteceu (lança o título A Receber e dá a baixa de uma vez, numa transação só)")
def registrar_entrada(dados: EntradaRegistrar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """O "Já foi recebido? Sim" do Novo título: o Pix que já caiu, o dinheiro que já está no caixa. Se qualquer parte for recusada (exercício fechado,
    conta errada, comprovante que falta quando o tipo da conta exige), nada é gravado."""
    with titulos_service.envio_unico(db, usuario, dados.chave_idempotencia):
        titulos_service.exigir_que_ja_aconteceu(db, dados.data_recebimento, "A data do recebimento")
        conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil).first()
        if not conta:
            raise HTTPException(status_code=404, detail="Categoria (conta contábil) não encontrada.")
        contabilidade.exigir_tipo_conta(conta, ["Receita"], "A categoria de uma entrada")
        _conferir_associado_e_fornecedor(db, dados.id_associado, dados.id_fornecedor)
        if dados.comprovante:
            _exigir_anexo_enviado(dados.comprovante, "comprovante do recebimento")
        titulo = TituloFinanceiro(
            tipo_titulo="A Receber", id_conta_contabil=dados.id_conta_contabil, id_associado=dados.id_associado, id_fornecedor=dados.id_fornecedor,
            descricao=dados.descricao, valor_original=dados.valor, saldo_devedor=dados.valor,
            data_vencimento=datetime.combine(dados.data_vencimento, datetime.min.time()),
        )

        def _auditoria(lancamento: LancamentoContabil) -> dict:
            return {
                "descricao": dados.descricao, "valor": str(dados.valor), "categoria": conta.descricao_conta,
                "data_vencimento": dados.data_vencimento.isoformat(), "data_recebimento": dados.data_recebimento.isoformat(),
                "forma_pagamento": dados.forma_pagamento, "id_lancamento": lancamento.id_lancamento,
            }

        titulo, lancamento = titulos_service.lancar_e_baixar(
            db, usuario=usuario, ip_origem=_ip_origem(request), titulo=titulo,
            baixa={
                "valor_pago": dados.valor, "forma_pagamento": dados.forma_pagamento,
                "id_conta_contabil_contrapartida": dados.id_conta_contabil_contrapartida, "id_centro_custo": dados.id_centro_custo,
                "data_competencia": datetime.combine(dados.data_recebimento, datetime.min.time()), "comprovante": dados.comprovante,
            },
            dados_da_auditoria=_auditoria, chave_idempotencia=dados.chave_idempotencia,
        )
    return {
        "mensagem": "Entrada registrada.", "id_titulo": titulo.id_titulo, "id_lancamento": lancamento.id_lancamento,
        "numero_sequencial": lancamento.numero_sequencial,
    }


# ==========================================
# NEGOCIAÇÃO/PARCELAMENTO DE DÉBITO (v3.2.2)
# ==========================================
@router.get("/api/negociacoes-divida/", summary="Listar Negociações de Dívida")
def listar_negociacoes_divida(id_associado: int = None, db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    consulta = db.query(NegociacaoDivida)
    if id_associado:
        consulta = consulta.filter(NegociacaoDivida.id_associado == id_associado)
    negociacoes = consulta.order_by(NegociacaoDivida.data_negociacao.desc()).all()
    return [
        {
            "id_negociacao": n.id_negociacao, "id_associado": n.id_associado, "valor_total": n.valor_total,
            "quantidade_parcelas": n.quantidade_parcelas, "termo": n.termo,
            "data_negociacao": n.data_negociacao.date().isoformat() if n.data_negociacao else None,
        }
        for n in negociacoes
    ]


@router.post("/api/negociacoes-divida/", summary="Negociar/Parcelar Débito em Atraso")
def negociar_divida_endpoint(dados: NegociacaoDividaCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.2.2 - título(s) vencido(s) de um associado viram um plano de parcelas novo. O(s)
    título(s) original(is) nunca são editados/apagados - ganham status "Renegociado" (ver
    app/services/negociacao.py::negociar_divida). Termo de confissão de dívida registrado em
    texto (assinatura eletrônica fica pra FASE 20, ainda não existe)."""
    for id_titulo_original in dados.ids_titulos_originais:
        auditoria_financeira.exigir_titulo_destravado(db, id_titulo_original, "renegociar a dívida")
    nova_negociacao = negociacao.negociar_divida(
        db, id_associado=dados.id_associado, ids_titulos_originais=dados.ids_titulos_originais,
        quantidade_parcelas=dados.quantidade_parcelas, termo=dados.termo, id_usuario=usuario.id_usuario,
    )
    registrar_auditoria(
        db, usuario, "negociacoes_divida", "CREATE", id_registro_afetado=nova_negociacao.id_negociacao,
        dados_depois={
            "id_associado": nova_negociacao.id_associado, "valor_total": str(nova_negociacao.valor_total),
            "quantidade_parcelas": nova_negociacao.quantidade_parcelas, "titulos_originais": dados.ids_titulos_originais,
        },
        ip_origem=_ip_origem(request),
    )
    recalcular_categoria_associado(db, nova_negociacao.id_associado, usuario=usuario, ip_origem=_ip_origem(request))
    return {
        "mensagem": "Dívida renegociada.", "id_negociacao": nova_negociacao.id_negociacao,
        "valor_total": nova_negociacao.valor_total, "quantidade_parcelas": nova_negociacao.quantidade_parcelas,
    }


# ==========================================
# RAZÃO CONTÁBIL (lançamentos em partida dobrada real, imutáveis)
# ==========================================
def _nome_conta(contas: dict, id_conta: int) -> str:
    conta = contas.get(id_conta)
    return conta.descricao_conta if conta else ""


def _serializar_lancamento(lancamento: LancamentoContabil, contas: dict) -> dict:
    return {
        "id_lancamento": lancamento.id_lancamento,
        "numero_sequencial": lancamento.numero_sequencial,
        "id_exercicio": lancamento.id_exercicio,
        "id_titulo": lancamento.id_titulo,
        "data": lancamento.data_lancamento.date().isoformat() if lancamento.data_lancamento else None,
        "data_competencia": lancamento.data_competencia.date().isoformat() if lancamento.data_competencia else None,
        "historico": lancamento.historico,
        "tipo_origem": lancamento.tipo_origem,
        "forma_pagamento": lancamento.forma_pagamento,
        "comprovante": lancamento.comprovante,
        "estornado": lancamento.estornado,
        "motivo_estorno": lancamento.motivo_estorno,
        "id_lancamento_estorno": lancamento.id_lancamento_estorno,
        "partidas": [
            {
                "id_conta": p.id_conta, "conta_contabil": _nome_conta(contas, p.id_conta),
                "tipo_partida": p.tipo_partida, "valor": p.valor, "id_centro_custo": p.id_centro_custo,
            }
            for p in lancamento.partidas
        ],
    }


@router.get("/api/livro-caixa/", summary="Extrato do Razão Contábil (partida dobrada); com `pagina`, paginado e com busca")
def listar_livro_caixa(
    busca: Optional[str] = None, pagina: Optional[int] = Query(None, ge=1), por_pagina: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro),
):
    """v5.4h - com `pagina`, devolve só aquela página (do lançamento mais novo para o mais antigo) e o `total` pelo mesmo filtro; sem `pagina`, devolve todos,
    como sempre (quem precisa do extrato inteiro segue funcionando). A `busca` acha pelo histórico ou pelo número do lançamento. O saldo das contas Ativo é
    sempre o de TODOS os lançamentos, calculado no banco (não depende da página)."""
    consulta = db.query(LancamentoContabil)
    texto = (busca or "").strip()
    if texto:
        condicoes = [LancamentoContabil.historico.ilike(f"%{texto}%")]
        numero = numero_que_cabe_no_banco(texto.lstrip("#"))
        if numero is not None:
            condicoes.append(LancamentoContabil.numero_sequencial == numero)
        consulta = consulta.filter(or_(*condicoes))
    total = consulta.count()
    consulta = consulta.order_by(LancamentoContabil.id_exercicio.desc(), LancamentoContabil.numero_sequencial.desc())
    if pagina is not None:
        consulta = consulta.offset((pagina - 1) * por_pagina).limit(por_pagina)
    lancamentos = consulta.all()
    contas = {c.id_conta: c for c in db.query(PlanoDeContas).all()}

    # v3.0 - "saldo em caixa" só tem sentido definido para contas Ativo (Caixa/Banco formal -
    # ContaFinanceira - é v3.1); somamos o efeito líquido (débito aumenta, crédito diminui) de
    # toda partida que toca uma conta Ativo, como indicador enquanto isso não existe.
    efeito = case((PartidaContabil.tipo_partida == contabilidade.DEBITO, PartidaContabil.valor), else_=-PartidaContabil.valor)
    saldo = (
        db.query(func.coalesce(func.sum(efeito), 0))
        .join(PlanoDeContas, PlanoDeContas.id_conta == PartidaContabil.id_conta)
        .filter(PlanoDeContas.tipo == "Ativo")
        .scalar()
    )
    resposta = {"lancamentos": [_serializar_lancamento(l, contas) for l in lancamentos], "saldo_contas_ativo": Decimal(str(saldo))}
    if pagina is not None:
        resposta.update({"total": total, "pagina": pagina, "por_pagina": por_pagina})
    return resposta


# v5.4h - SAÍDA REGISTRADA (decisão do Presidente, 2026-10-08). O sistema é só o REGISTRO do que já aconteceu: nada de fila de "aguardando
# assinatura" (a dupla assinatura é do banco). A saída entra com categoria, nota fiscal e comprovante, e a Auditoria financeira do Conselho
# Fiscal confere depois do fato. O título, a baixa e a Auditoria entram juntos: se qualquer parte for recusada ou falhar, nada fica gravado.


def _exigir_anexo_enviado(caminho: str, qual: str) -> None:
    """O anexo tem de ser um arquivo que `POST /api/comprovantes/` guardou: um texto qualquer deixaria a Auditoria do Conselho Fiscal sem o que abrir."""
    pasta_e_nome = armazenamento.separar_url(caminho)
    if not pasta_e_nome or pasta_e_nome[0] != "comprovantes" or armazenamento.obter().ler(*pasta_e_nome) is None:
        raise HTTPException(status_code=400, detail=f"O arquivo do anexo ({qual}) não foi encontrado. Envie o arquivo de novo.")


def _saida_ja_registrada(db: Session, dados: SaidaRegistrar) -> Optional[tuple[TituloFinanceiro, LancamentoContabil]]:
    """O mesmo envio que chegou de novo (clique duplo, queda da rede): cada arquivo enviado ganha um nome só dele, então a mesma nota E o mesmo comprovante,
    com o mesmo valor, data, contas e quem recebeu, são a mesma saída. A estornada não conta: pode ser registrada de novo."""
    return (
        db.query(TituloFinanceiro, LancamentoContabil)
        .join(LancamentoContabil, LancamentoContabil.id_titulo == TituloFinanceiro.id_titulo)
        .filter(
            TituloFinanceiro.tipo_titulo == "A Pagar", TituloFinanceiro.nota_fiscal == dados.nota_fiscal, TituloFinanceiro.valor_original == dados.valor,
            TituloFinanceiro.id_conta_contabil == dados.id_conta_contabil, TituloFinanceiro.id_fornecedor == dados.id_fornecedor,
            TituloFinanceiro.id_associado == dados.id_associado,
            LancamentoContabil.tipo_origem == "BAIXA_TITULO", LancamentoContabil.estornado.is_(False), LancamentoContabil.comprovante == dados.comprovante,
            LancamentoContabil.data_competencia == datetime.combine(dados.data_pagamento, datetime.min.time()),
            LancamentoContabil.partidas.any(PartidaContabil.id_conta == dados.id_conta_contabil_contrapartida),
        )
        .order_by(LancamentoContabil.id_lancamento).first()
    )


@router.post("/api/saidas/registrar", summary="Registrar uma saída que já aconteceu (lança o título e dá a baixa de uma vez)")
def registrar_saida(dados: SaidaRegistrarComChave, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    # v9.6d: uma transação só (app/services/titulos.py::lancar_e_baixar). Se a baixa for recusada, nada fica gravado (antes, o título era gravado e
    # apagado logo depois); com a chave de envio, o mesmo envio que chega duas vezes não lança duas vezes. Mesmas respostas de antes.
    with titulos_service.envio_unico(db, usuario, dados.chave_idempotencia):
        titulos_service.exigir_que_ja_aconteceu(db, dados.data_despesa, "A data da despesa")
        titulos_service.exigir_que_ja_aconteceu(db, dados.data_pagamento, "A data do pagamento")
        conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil).first()
        if not conta:
            raise HTTPException(status_code=404, detail="Categoria (conta contábil) não encontrada.")
        contabilidade.exigir_tipo_conta(conta, ["Despesa"], "A categoria de uma saída")
        _conferir_associado_e_fornecedor(db, dados.id_associado, dados.id_fornecedor)

        _exigir_anexo_enviado(dados.nota_fiscal, "nota fiscal")
        _exigir_anexo_enviado(dados.comprovante, "comprovante do pagamento")

        dias_ate_o_lancamento = max(0, (lancamento_tardio.hoje_da_associacao(db) - dados.data_pagamento).days)
        tardio = dias_ate_o_lancamento > lancamento_tardio.dias_para_lancamento_tardio(db)
        if db.get_bind().dialect.name == "postgresql":  # dois envios iguais ao mesmo tempo passam um de cada vez, e o segundo já acha o primeiro
            db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"saida:{dados.nota_fiscal}"))))
        repetida = _saida_ja_registrada(db, dados)
        if repetida:
            titulo, lancamento = repetida
            return {
                "mensagem": "Esta saída já estava registrada: nada foi lançado de novo.", "id_titulo": titulo.id_titulo, "id_lancamento": lancamento.id_lancamento,
                "numero_sequencial": lancamento.numero_sequencial, "dias_ate_o_lancamento": dias_ate_o_lancamento, "lancamento_tardio": tardio,
            }

        titulo = TituloFinanceiro(
            tipo_titulo="A Pagar", id_conta_contabil=dados.id_conta_contabil, id_associado=dados.id_associado, id_fornecedor=dados.id_fornecedor,
            descricao=dados.descricao, valor_original=dados.valor, saldo_devedor=dados.valor,
            data_vencimento=datetime.combine(dados.data_despesa, datetime.min.time()), nota_fiscal=dados.nota_fiscal,
        )

        def _auditoria(lancamento: LancamentoContabil) -> dict:
            return {
                "descricao": titulo.descricao, "valor": str(dados.valor), "categoria": conta.descricao_conta,
                "data_despesa": dados.data_despesa.isoformat(), "data_pagamento": dados.data_pagamento.isoformat(),
                "forma_pagamento": dados.forma_pagamento, "dias_ate_o_lancamento": dias_ate_o_lancamento, "lancamento_tardio": tardio,
                "id_lancamento": lancamento.id_lancamento,
            }

        titulo, lancamento = titulos_service.lancar_e_baixar(
            db, usuario=usuario, ip_origem=_ip_origem(request), titulo=titulo,
            baixa={
                "valor_pago": dados.valor, "forma_pagamento": dados.forma_pagamento,
                "id_conta_contabil_contrapartida": dados.id_conta_contabil_contrapartida, "id_centro_custo": dados.id_centro_custo,
                "data_competencia": datetime.combine(dados.data_pagamento, datetime.min.time()), "comprovante": dados.comprovante,
            },
            dados_da_auditoria=_auditoria, chave_idempotencia=dados.chave_idempotencia,
        )
    return {
        "mensagem": "Saída registrada.", "id_titulo": titulo.id_titulo, "id_lancamento": lancamento.id_lancamento,
        "numero_sequencial": lancamento.numero_sequencial, "dias_ate_o_lancamento": dias_ate_o_lancamento, "lancamento_tardio": tardio,
    }


@router.post("/baixar-titulo/", summary="Baixar Título / Razão Contábil")
def baixar_titulo(dados: BaixarTituloComChave, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    # v9.6d: a regra da baixa mora em app/services/titulos.py::aplicar_baixa (a mesma de quem lança e dá a baixa de uma vez); a entrada da Auditoria
    # grava na mesma transação do lançamento; com a chave de envio, a mesma baixa que chega duas vezes não paga em dobro. Mesmas respostas de antes.
    with titulos_service.baixa_unica(db, usuario, dados.chave_idempotencia):
        # a data antes do exercício: para o ano que vem, a recusa é "no futuro", e não "abra o exercício"
        titulos_service.exigir_que_ja_aconteceu(db, dados.data_competencia)
        contabilidade.exigir_exercicio_aberto(db, dados.data_competencia)
        titulo = titulos_service.titulo_travado(db, dados.id_titulo)
        if not titulo:
            raise HTTPException(status_code=404, detail="Título não encontrado.")
        try:
            baixa = titulos_service.aplicar_baixa(db, titulo=titulo, dados=dados, id_usuario=usuario.id_usuario)
            depois = titulos_service.dados_da_baixa_para_auditoria(titulo, baixa.lancamento, dados.valor_pago, baixa.excedente)
            if dados.chave_idempotencia:
                depois["chave_idempotencia"] = dados.chave_idempotencia
            registrar_auditoria(
                db, usuario, "lancamentos_contabeis", "BAIXA_TITULO", id_registro_afetado=baixa.lancamento.id_lancamento,
                dados_depois=depois, ip_origem=_ip_origem(request), confirmar=False,
            )
            db.commit()
        except BaseException:
            db.rollback()
            raise
        db.refresh(baixa.lancamento)
    if titulo.id_associado:
        # v1.1 - pagamento é o gatilho principal: pode tirar o associado de Inadimplente.
        recalcular_categoria_associado(db, titulo.id_associado)
    return {
        "mensagem": "Lançamento registrado no razão contábil.", "saldo_restante": titulo.saldo_devedor,
        "id_lancamento": baixa.lancamento.id_lancamento, "numero_sequencial": baixa.lancamento.numero_sequencial,
        "id_credito_gerado": baixa.credito.id_credito if baixa.credito else None,
    }


@router.post("/api/lancamentos/{id_lancamento}/estornar", summary="Estornar Lançamento Contábil")
def estornar_lancamento_endpoint(id_lancamento: int, dados: EstornoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.0 - imutabilidade: lançamento registrado nunca é editado nem apagado. Correção é
    estorno motivado (novo lançamento com cada partida invertida, mesmo valor) + o lançamento
    original marcado `estornado`, nunca removido - ambos ficam visíveis no razão contábil. O que nasceu do lançamento (crédito, receita reconhecida,
    doação) é desfeito junto, conforme a origem dele: app/services/estorno.py."""
    original, lancado, desfeito = estorno.estornar(db, id_lancamento=id_lancamento, motivo=dados.motivo, id_usuario=usuario.id_usuario, ip_origem=_ip_origem(request))
    registrar_auditoria(
        db, usuario, "lancamentos_contabeis", "ESTORNO", id_registro_afetado=original.id_lancamento,
        dados_antes={"estornado": False},
        dados_depois={"id_lancamento_estorno": lancado.id_lancamento, "numero_sequencial": lancado.numero_sequencial, "motivo": dados.motivo, **desfeito},
        ip_origem=_ip_origem(request), confirmar=False,
    )
    db.commit()
    if original.id_titulo:
        id_associado = db.query(TituloFinanceiro.id_associado).filter(TituloFinanceiro.id_titulo == original.id_titulo).scalar()
        if id_associado:
            recalcular_categoria_associado(db, id_associado)
    return {"mensagem": "Lançamento estornado.", "id_lancamento_estorno": lancado.id_lancamento, "numero_sequencial": lancado.numero_sequencial}


# ==========================================
# TRANSFERÊNCIA ENTRE CONTAS FINANCEIRAS
# ==========================================
@router.post("/api/transferencias/", summary="Transferência entre Contas Financeiras")
def criar_transferencia(dados: TransferenciaCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.1 - transferência entre contas (ex.: Caixa -> Conta Corrente) como operação própria,
    não duas entradas soltas que podem divergir: por baixo, é só mais um caso de uso de
    `contabilidade.criar_lancamento` (débito na conta de destino, crédito na de origem), exposto
    aqui pra quem opera não precisar montar a partida na mão."""
    contabilidade.exigir_exercicio_aberto(db, dados.data_competencia)
    if dados.id_conta_financeira_origem == dados.id_conta_financeira_destino:
        raise HTTPException(status_code=400, detail="A conta de origem e a de destino não podem ser a mesma.")
    origem = db.query(ContaFinanceira).filter(ContaFinanceira.id_conta_financeira == dados.id_conta_financeira_origem).first()
    if not origem:
        raise HTTPException(status_code=404, detail="Conta financeira de origem não encontrada.")
    destino = db.query(ContaFinanceira).filter(ContaFinanceira.id_conta_financeira == dados.id_conta_financeira_destino).first()
    if not destino:
        raise HTTPException(status_code=404, detail="Conta financeira de destino não encontrada.")

    partidas = [
        (destino.id_conta, contabilidade.DEBITO, dados.valor, dados.id_centro_custo),
        (origem.id_conta, contabilidade.CREDITO, dados.valor, dados.id_centro_custo),
    ]
    lancamento = contabilidade.criar_lancamento(
        db, historico=dados.historico, tipo_origem="TRANSFERENCIA",
        partidas=partidas, id_usuario=usuario.id_usuario,
        data_competencia=dados.data_competencia, comprovante=dados.comprovante,
    )
    db.commit()
    db.refresh(lancamento)
    registrar_auditoria(
        db, usuario, "lancamentos_contabeis", "TRANSFERENCIA", id_registro_afetado=lancamento.id_lancamento,
        dados_depois={
            "id_conta_financeira_origem": origem.id_conta_financeira, "id_conta_financeira_destino": destino.id_conta_financeira,
            "valor": str(dados.valor), "numero_sequencial": lancamento.numero_sequencial,
        },
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Transferência registrada.", "id_lancamento": lancamento.id_lancamento, "numero_sequencial": lancamento.numero_sequencial}


# ==========================================
# PLANOS DE CONTRIBUIÇÃO (mensalidades) E REAJUSTE
# ==========================================
@router.get("/api/planos-contribuicao/", summary="Listar Planos de Contribuição")
def listar_planos_contribuicao(db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    planos = db.query(PlanoDeContribuicao).order_by(PlanoDeContribuicao.categoria).all()
    resultado = []
    for p in planos:
        try:
            valor = contribuicoes.valor_vigente(db, p.id_plano, datetime.utcnow())
        except HTTPException:
            valor = None
        resultado.append({
            "id_plano": p.id_plano, "categoria": p.categoria, "descricao": p.descricao,
            "periodicidade": p.periodicidade, "dia_vencimento": p.dia_vencimento,
            "cobranca_por_nucleo_familiar": p.cobranca_por_nucleo_familiar,
            "id_conta_contabil": p.id_conta_contabil, "ativo": p.ativo, "valor_vigente": valor,
            # v9.6a - a conta de receita a reconhecer (plano não mensal) e, em palavras, quando o plano é cobrado ("todo mês", "em janeiro e julho")
            "id_conta_contabil_receita_diferida": p.id_conta_contabil_receita_diferida,
            "quando_cobra": contribuicoes.quando_cobra(meses) if (meses := contribuicoes.meses_da_periodicidade(p.periodicidade)) else None,
        })
    return resultado


def _plano_ativo_igual(db: Session, categoria: str, periodicidade: str, *, exceto: Optional[int] = None) -> Optional[PlanoDeContribuicao]:
    """v9.6a - o plano ATIVO da mesma categoria e periodicidade (a cobrança usa um só: dois iguais deixariam a categoria sem cobrança)."""
    consulta = db.query(PlanoDeContribuicao).filter(
        PlanoDeContribuicao.ativo.is_(True),
        PlanoDeContribuicao.categoria == categoria,
        func.lower(PlanoDeContribuicao.periodicidade) == periodicidade.strip().lower(),
    )
    if exceto is not None:
        consulta = consulta.filter(PlanoDeContribuicao.id_plano != exceto)
    return consulta.first()


def _recusar_plano_igual(db: Session, categoria: str, periodicidade: str, *, exceto: Optional[int] = None) -> None:
    igual = _plano_ativo_igual(db, categoria, periodicidade, exceto=exceto)
    if igual:
        raise HTTPException(
            status_code=409,
            detail=f"Já existe o plano ativo \"{igual.descricao}\" para a categoria {categoria}, {periodicidade.strip().lower()}. "
                   "Cada categoria tem um plano ativo por forma de pagamento: para trocar, desative o atual antes.",
        )


@router.post("/api/planos-contribuicao/", summary="Cadastrar Plano de Contribuição")
def cadastrar_plano_contribuicao(dados: PlanoDeContribuicaoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil não encontrada.")
    contabilidade.exigir_tipo_conta(conta, ["Receita"], "A conta contábil de um plano de contribuição")
    # v9.6a - a periodicidade tem de ser uma que a cobrança sabe fazer; plano de vários meses (semestral, anual) entra numa conta de PASSIVO de
    # receita a reconhecer e vira receita mês a mês; e cada categoria tem um só plano ativo por periodicidade (decisão do Presidente, 21/11/2026).
    meses = contribuicoes.meses_da_periodicidade(dados.periodicidade)
    if meses is None:
        raise HTTPException(
            status_code=400,
            detail=f"A periodicidade \"{dados.periodicidade}\" não é cobrada pelo sistema: use Mensal, Bimestral, Trimestral, Semestral ou Anual.",
        )
    id_conta_diferida = None
    if meses > 1:
        if not dados.id_conta_contabil_receita_diferida:
            raise HTTPException(
                status_code=400,
                detail="Plano que não é mensal precisa da conta de receita a reconhecer (Passivo): o valor do período vira receita mês a mês.",
            )
        conta_diferida = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil_receita_diferida).first()
        if not conta_diferida:
            raise HTTPException(status_code=404, detail="Conta de receita a reconhecer não encontrada.")
        contabilidade.exigir_tipo_conta(conta_diferida, ["Passivo"], "A conta de receita a reconhecer de um plano de contribuição")
        id_conta_diferida = conta_diferida.id_conta
    _recusar_plano_igual(db, dados.categoria, dados.periodicidade)

    novo_plano = PlanoDeContribuicao(
        categoria=dados.categoria, descricao=dados.descricao, periodicidade=dados.periodicidade,
        dia_vencimento=dados.dia_vencimento, cobranca_por_nucleo_familiar=dados.cobranca_por_nucleo_familiar,
        id_conta_contabil=dados.id_conta_contabil, id_conta_contabil_receita_diferida=id_conta_diferida,
    )
    db.add(novo_plano)
    db.flush()
    # o valor inicial vale desde o dia 1 do mês do cadastro (no dia de Belém): a cobrança do mês usa o valor do dia 1, e o plano novo já entra nela
    hoje = lancamento_tardio.hoje_da_associacao(db)
    db.add(ValorPlanoContribuicao(
        id_plano=novo_plano.id_plano, valor=dados.valor_inicial,
        data_vigencia_inicio=datetime(hoje.year, hoje.month, 1), id_usuario_registro=usuario.id_usuario,
    ))
    db.commit()
    registrar_auditoria(
        db, usuario, "planos_contribuicao", "CREATE", id_registro_afetado=novo_plano.id_plano,
        dados_depois={
            "categoria": novo_plano.categoria, "descricao": novo_plano.descricao, "periodicidade": novo_plano.periodicidade,
            "valor_inicial": str(dados.valor_inicial),
        },
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Plano de contribuição cadastrado.", "id_plano": novo_plano.id_plano}


@router.put("/api/planos-contribuicao/{id_plano}/ativo", summary="Ativar/Desativar Plano de Contribuição")
def alternar_plano_contribuicao(id_plano: int, ativo: bool, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v9.6a - desativar um plano (trocar por outro, deixar de cobrar uma periodicidade) sem apagar nada: os títulos já gerados continuam; só
    deixa de entrar na cobrança. Reativar respeita a regra de um plano ativo por categoria e periodicidade."""
    plano = db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.id_plano == id_plano).first()
    if not plano:
        raise HTTPException(status_code=404, detail="Plano de contribuição não encontrado.")
    if ativo and not plano.ativo:
        _recusar_plano_igual(db, plano.categoria, plano.periodicidade, exceto=plano.id_plano)
    dados_antes = {"ativo": plano.ativo}
    plano.ativo = ativo
    db.commit()
    registrar_auditoria(
        db, usuario, "planos_contribuicao", "UPDATE", id_registro_afetado=plano.id_plano,
        dados_antes=dados_antes, dados_depois={"ativo": plano.ativo}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Plano ativado." if ativo else "Plano desativado."}


@router.post("/api/planos-contribuicao/{id_plano}/reajustar", summary="Reajustar valor de um Plano de Contribuição")
def reajustar_plano_contribuicao(id_plano: int, dados: ReajusteCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.2 - reajuste NUNCA edita o valor anterior: encerra a vigência da linha corrente
    (`data_vigencia_fim`) e cria uma linha nova - histórico de quanto se cobrava em cada época
    preservado para sempre, mesmo espírito de toda versão deste plano que trata dinheiro."""
    plano = db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.id_plano == id_plano).first()
    if not plano:
        raise HTTPException(status_code=404, detail="Plano de contribuição não encontrado.")
    vigente = (
        db.query(ValorPlanoContribuicao)
        .filter(ValorPlanoContribuicao.id_plano == id_plano, ValorPlanoContribuicao.data_vigencia_fim.is_(None))
        .order_by(ValorPlanoContribuicao.data_vigencia_inicio.desc())
        .first()
    )
    if vigente and dados.data_vigencia_inicio <= vigente.data_vigencia_inicio:
        raise HTTPException(status_code=400, detail="A nova vigência precisa começar depois da vigência atual.")
    if vigente:
        vigente.data_vigencia_fim = dados.data_vigencia_inicio
    novo_valor = ValorPlanoContribuicao(
        id_plano=id_plano, valor=dados.valor, data_vigencia_inicio=dados.data_vigencia_inicio,
        motivo_reajuste=dados.motivo, id_usuario_registro=usuario.id_usuario,
    )
    db.add(novo_valor)
    db.commit()
    registrar_auditoria(
        db, usuario, "valores_plano_contribuicao", "REAJUSTE", id_registro_afetado=id_plano,
        dados_antes={"valor_anterior": str(vigente.valor)} if vigente else None,
        dados_depois={"valor_novo": str(dados.valor), "motivo": dados.motivo, "data_vigencia_inicio": dados.data_vigencia_inicio.isoformat()},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Reajuste registrado."}


# ==========================================
# ISENÇÕES DE CONTRIBUIÇÃO
# ==========================================
@router.get("/api/isencoes-contribuicao/", summary="Listar Isenções de Contribuição")
def listar_isencoes_contribuicao(id_associado: int = None, db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    consulta = db.query(IsencaoContribuicao)
    if id_associado:
        consulta = consulta.filter(IsencaoContribuicao.id_associado == id_associado)
    isencoes = consulta.order_by(IsencaoContribuicao.data_inicio.desc()).all()
    return [
        {
            "id_isencao": i.id_isencao, "id_associado": i.id_associado, "id_plano": i.id_plano,
            "motivo": i.motivo, "percentual_desconto": i.percentual_desconto,
            "data_inicio": i.data_inicio.date().isoformat() if i.data_inicio else None,
            "data_fim": i.data_fim.date().isoformat() if i.data_fim else None,
        }
        for i in isencoes
    ]


@router.post("/api/isencoes-contribuicao/", summary="Cadastrar Isenção de Contribuição")
def cadastrar_isencao_contribuicao(dados: IsencaoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    if not db.query(Associado).filter(Associado.id_associado == dados.id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if dados.id_plano and not db.query(PlanoDeContribuicao).filter(PlanoDeContribuicao.id_plano == dados.id_plano).first():
        raise HTTPException(status_code=404, detail="Plano de contribuição não encontrado.")
    nova_isencao = IsencaoContribuicao(
        id_associado=dados.id_associado, id_plano=dados.id_plano, motivo=dados.motivo,
        percentual_desconto=dados.percentual_desconto, data_inicio=dados.data_inicio or datetime.utcnow(),
        data_fim=dados.data_fim, id_usuario_aprovador=usuario.id_usuario,
    )
    db.add(nova_isencao)
    db.commit()
    db.refresh(nova_isencao)
    registrar_auditoria(
        db, usuario, "isencoes_contribuicao", "CREATE", id_registro_afetado=nova_isencao.id_isencao,
        dados_depois={"id_associado": nova_isencao.id_associado, "motivo": nova_isencao.motivo, "percentual_desconto": str(nova_isencao.percentual_desconto)},
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Isenção cadastrada.", "id_isencao": nova_isencao.id_isencao}


# ==========================================
# CAMPANHA DE DESCONTO POR PAGAMENTO ANTECIPADO EM BLOCO (v3.2.3)
# ==========================================
@router.get("/api/campanhas-desconto-antecipado/", summary="Listar Campanhas de Desconto por Pagamento Antecipado")
def listar_campanhas_desconto_antecipado(db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    campanhas = db.query(CampanhaDescontoAntecipado).order_by(CampanhaDescontoAntecipado.data_vigencia_inicio.desc()).all()
    return [
        {
            "id_campanha": c.id_campanha, "percentual_desconto": c.percentual_desconto,
            "quantidade_meses": c.quantidade_meses,
            "meses_gatilho": [int(m) for m in c.meses_gatilho.split(",") if m.strip()],
            "id_conta_contabil_receita_diferida": c.id_conta_contabil_receita_diferida,
            "motivo": c.motivo, "ativo": c.ativo,
            "data_vigencia_inicio": c.data_vigencia_inicio.date().isoformat() if c.data_vigencia_inicio else None,
            "data_vigencia_fim": c.data_vigencia_fim.date().isoformat() if c.data_vigencia_fim else None,
        }
        for c in campanhas
    ]


@router.post("/api/campanhas-desconto-antecipado/", summary="Cadastrar nova vigência de Campanha de Desconto por Pagamento Antecipado")
def cadastrar_campanha_desconto_antecipado(dados: CampanhaDescontoAntecipadoCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.2.3 - versionado como reajuste de mensalidade: NUNCA edita uma campanha anterior, só
    encerra a vigência dela (`data_vigencia_fim`) e cria uma linha nova - título-bloco já gerado
    guarda a referência congelada (`TituloFinanceiro.id_campanha_desconto_antecipado`), então
    mudar a regra aqui nunca afeta quem já pagou."""
    conta = db.query(PlanoDeContas).filter(PlanoDeContas.id_conta == dados.id_conta_contabil_receita_diferida).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta contábil de receita diferida não encontrada.")
    contabilidade.exigir_tipo_conta(conta, ["Passivo"], "A conta de receita diferida da campanha")

    vigente = (
        db.query(CampanhaDescontoAntecipado)
        .filter(CampanhaDescontoAntecipado.ativo.is_(True), CampanhaDescontoAntecipado.data_vigencia_fim.is_(None))
        .order_by(CampanhaDescontoAntecipado.data_vigencia_inicio.desc())
        .first()
    )
    agora = datetime.utcnow()
    if vigente:
        vigente.data_vigencia_fim = agora

    nova = CampanhaDescontoAntecipado(
        percentual_desconto=dados.percentual_desconto, quantidade_meses=dados.quantidade_meses,
        meses_gatilho=",".join(str(m) for m in dados.meses_gatilho),
        id_conta_contabil_receita_diferida=dados.id_conta_contabil_receita_diferida,
        motivo=dados.motivo, data_vigencia_inicio=agora, id_usuario_registro=usuario.id_usuario,
    )
    db.add(nova)
    db.commit()
    db.refresh(nova)
    registrar_auditoria(
        db, usuario, "campanhas_desconto_antecipado", "CREATE", id_registro_afetado=nova.id_campanha,
        dados_depois={
            "percentual_desconto": str(nova.percentual_desconto), "quantidade_meses": nova.quantidade_meses,
            "meses_gatilho": nova.meses_gatilho, "motivo": nova.motivo,
        },
        ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Campanha cadastrada.", "id_campanha": nova.id_campanha}


@router.put("/api/campanhas-desconto-antecipado/{id_campanha}/ativo", summary="Ativar/Inativar Campanha de Desconto por Pagamento Antecipado")
def alternar_campanha_desconto_antecipado(id_campanha: int, ativo: bool, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    campanha = db.query(CampanhaDescontoAntecipado).filter(CampanhaDescontoAntecipado.id_campanha == id_campanha).first()
    if not campanha:
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")
    dados_antes = {"ativo": campanha.ativo}
    campanha.ativo = ativo
    db.commit()
    registrar_auditoria(
        db, usuario, "campanhas_desconto_antecipado", "UPDATE", id_registro_afetado=campanha.id_campanha,
        dados_antes=dados_antes, dados_depois={"ativo": campanha.ativo}, ip_origem=_ip_origem(request),
    )
    return {"mensagem": "Campanha atualizada."}


@router.post("/api/titulos/gerar-cobranca-bloco", summary="Gerar título-bloco com desconto por pagamento antecipado")
def gerar_cobranca_bloco_endpoint(dados: GerarCobrancaBlocoRequest, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.2.3 - ação explícita (nunca detecção automática): gera UM título cobrindo o bloco
    inteiro (semestre/ano, conforme a campanha vigente) com o desconto já aplicado - um PIX, um
    pagamento. Só permitido em mês-gatilho de campanha vigente e ativa, e só se nenhum título já
    cobrir algum mês do intervalo (ver app/services/contribuicoes.py::gerar_cobranca_bloco)."""
    titulo = contribuicoes.gerar_cobranca_bloco(
        db, id_associado=dados.id_associado, id_plano_contribuicao=dados.id_plano_contribuicao,
        competencia_inicio=dados.competencia_inicio, id_usuario=usuario.id_usuario, ip_origem=_ip_origem(request),
    )
    return {
        "mensagem": "Título-bloco gerado.", "id_titulo": titulo.id_titulo,
        "competencia": titulo.competencia, "competencia_fim": titulo.competencia_fim,
        "valor_original": titulo.valor_original,
    }


# ==========================================
# GERAÇÃO DE COBRANÇAS EM LOTE (idempotente por competência)
# ==========================================
@router.post("/api/contribuicoes/gerar-cobrancas/", summary="Gerar Cobranças em lote (com prévia)")
def gerar_cobrancas_endpoint(dados: GerarCobrancasRequest, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """v3.2 - `confirmar=false` (padrão) é só a PRÉVIA obrigatória (quantas, para quem, total) -
    nada é gravado. `confirmar=true` grava de fato, e é sempre seguro rodar de novo na mesma
    competência: título já gerado nunca duplica (ver `TituloFinanceiro.uq_titulo_cobranca_por_competencia`
    e `app/services/contribuicoes.py::gerar_cobrancas`)."""
    return contribuicoes.gerar_cobrancas(
        db, competencia=dados.competencia, confirmar=dados.confirmar, id_usuario=usuario.id_usuario, ip_origem=_ip_origem(request),
    )


# ==========================================
# PIX ESTÁTICO (copia e cola de uma cobrança)
# ==========================================
@router.get("/api/titulos/{id_titulo}/pix", summary="Gerar Pix Copia e Cola de um título")
def gerar_pix_titulo(id_titulo: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    titulo = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == id_titulo).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")
    titulos_service.exigir_titulo_em_aberto(titulo)

    payload = pix_service.payload_pix_do_titulo(db, titulo)
    return {"payload": payload, "valor": titulo.saldo_devedor}


# ==========================================
# CRÉDITO DE ASSOCIADO (pagamento a maior)
# ==========================================
@router.get("/api/creditos-associado/{id_associado}", summary="Listar Créditos de um Associado")
def listar_creditos_associado(id_associado: int, db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    creditos = db.query(CreditoAssociado).filter(CreditoAssociado.id_associado == id_associado).order_by(CreditoAssociado.data_criacao.desc()).all()
    return [
        {
            "id_credito": c.id_credito, "valor": c.valor, "valor_original": c.valor_original,
            "origem": c.origem, "id_titulo_origem": c.id_titulo_origem,
            "data_criacao": c.data_criacao.date().isoformat() if c.data_criacao else None,
        }
        for c in creditos
    ]


@router.post("/api/creditos-associado/aplicar", summary="Aplicar Crédito de Associado em um título")
def aplicar_credito_endpoint(dados: AplicarCreditoRequest, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    exercicio = contabilidade.exigir_exercicio_aberto(db)
    # a mesma ordem do estorno (título, depois crédito), para um não esperar pelo outro
    titulo = titulos_service.titulo_travado(db, dados.id_titulo)
    credito = db.query(CreditoAssociado).filter(CreditoAssociado.id_credito == dados.id_credito).with_for_update().populate_existing().first()
    if not credito:
        raise HTTPException(status_code=404, detail="Crédito não encontrado.")
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")
    titulos_service.exigir_titulo_em_aberto(titulo)

    valor_aplicado = contribuicoes.aplicar_credito(
        db, credito=credito, titulo=titulo, id_conta_contabil_adiantamento=dados.id_conta_contabil_adiantamento,
        exercicio=exercicio, id_usuario=usuario.id_usuario,
    )
    db.commit()
    registrar_auditoria(
        db, usuario, "creditos_associado", "APLICACAO", id_registro_afetado=credito.id_credito,
        dados_depois={"id_titulo": titulo.id_titulo, "valor_aplicado": str(valor_aplicado), "saldo_credito_restante": str(credito.valor)},
        ip_origem=_ip_origem(request),
    )
    if titulo.id_associado:
        recalcular_categoria_associado(db, titulo.id_associado)
    return {"mensagem": "Crédito aplicado.", "valor_aplicado": valor_aplicado, "saldo_credito_restante": credito.valor, "saldo_devedor_titulo": titulo.saldo_devedor}


# ==========================================
# CONCILIAÇÃO BANCÁRIA MANUAL (OFX/CSV)
# ==========================================
@router.post("/api/conciliacao/importar", summary="Importar extrato (OFX/CSV) e sugerir correspondências")
async def importar_extrato(arquivo: UploadFile = File(...), db: Session = Depends(get_db), _usuario=Depends(_permissao_financeiro)):
    conteudo_bruto = await arquivo.read()
    try:
        conteudo = conteudo_bruto.decode("utf-8")
    except UnicodeDecodeError:
        conteudo = conteudo_bruto.decode("latin-1")
    transacoes = conciliacao.parse_extrato(arquivo.filename or "", conteudo)
    return {"transacoes": conciliacao.sugerir_correspondencias(db, transacoes)}



# ==========================================
# v9.6b - PENDÊNCIAS DO MÓDULO (a Visão geral e os números do menu)
# ==========================================
_MAXIMO_DE_COMPRAS_NA_VISAO_GERAL = 20


@router.get("/api/financeiro/pendencias", summary="O que precisa de quem opera o Financeiro hoje: o que está em atraso e o que espera a sua decisão")
def pendencias_do_financeiro(db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    """Um pedido só para a Visão geral do Financeiro (os lugares que mudam sozinhos) e para os números ao lado das telas no menu do módulo. Só de
    quem opera (`financeiro`): quem só audita (`financeiro_auditar`) recebe 403 e continua indo ao Conselho Fiscal. Só contagens e somas, sem nome
    de associado; as compras são as que esperam a assinatura DESTA pessoa (alçada, cargo e delegação; nunca as que ela mesma pediu), e aprovar
    continua passando por `POST /solicitacoes-compra/{id}/aprovar`, que revalida tudo. O "em atraso" é contado no dia de Belém."""
    from app.models.compras import ReembolsoDespesa
    from app.models.conselho_fiscal import ABERTO, AuditoriaDeTitulo, QuestionamentoLancamento
    from app.models.core import Usuario
    from app.models.fechamento import FechamentoMensal
    from app.services import compras as compras_service, doacao_online

    hoje = lancamento_tardio.hoje_da_associacao(db)
    inicio_de_hoje = datetime(hoje.year, hoje.month, hoje.day)
    id_usuario = usuario.id_usuario

    # compras que esperam a minha assinatura
    aguardando = compras_service.solicitacoes_que_aguardam_a_assinatura(db, id_usuario)
    mostradas = aguardando[:_MAXIMO_DE_COMPRAS_NA_VISAO_GERAL]
    ids_fornecedores = {p["solicitacao"].id_fornecedor for p in mostradas if p["solicitacao"].id_fornecedor}
    fornecedores = dict(
        db.query(Fornecedor.id_fornecedor, Fornecedor.razao_social).filter(Fornecedor.id_fornecedor.in_(ids_fornecedores)).all()
    ) if ids_fornecedores else {}
    ids_usuarios = {p["solicitacao"].id_usuario_solicitante for p in mostradas if p["solicitacao"].id_usuario_solicitante}
    ids_usuarios |= {a.id_usuario_aprovador for p in mostradas for a in p["assinaturas"] if a.id_usuario_aprovador}
    nomes = dict(
        db.query(Associado.id_usuario, Pessoa.nome_completo).join(Pessoa, Pessoa.id_pessoa == Associado.id_pessoa)
        .filter(Associado.id_usuario.in_(ids_usuarios)).all()
    ) if ids_usuarios else {}
    emails = {u.id_usuario: u.email for u in db.query(Usuario).filter(Usuario.id_usuario.in_(ids_usuarios)).all()} if ids_usuarios else {}

    # a mesma regra da trilha de aprovação em Compras (GET /api/solicitacoes-compra/{id}/aprovacoes): o nome do associado e, sem associado,
    # o e-mail de acesso; a rota exige `financeiro`, que já vê esse e-mail em Compras (conferido na revisão de 23/11/2026)
    def _nome(id_do_usuario: Optional[int]) -> Optional[str]:
        return (nomes.get(id_do_usuario) or emails.get(id_do_usuario)) if id_do_usuario else None

    compras_para_aprovar = {
        "total": len(aguardando),
        "itens": [
            {
                "id_solicitacao": p["solicitacao"].id_solicitacao, "descricao": p["solicitacao"].descricao, "valor": p["solicitacao"].valor_estimado,
                "fornecedor": fornecedores.get(p["solicitacao"].id_fornecedor), "data_solicitacao": p["solicitacao"].data_solicitacao,
                "solicitante": _nome(p["solicitacao"].id_usuario_solicitante),
                "alcada": {
                    "valor_minimo": p["alcada"].valor_minimo, "valor_maximo": p["alcada"].valor_maximo, "cargos": p["cargos"], "exigidas": p["exigidas"],
                },
                "assinaturas": [{"nome": _nome(a.id_usuario_aprovador), "data": a.data_aprovacao} for a in p["assinaturas"]],
                "faltam_cotacoes": p["faltam_cotacoes"],
            }
            for p in mostradas
        ],
    }

    # Pix do site para conferir (os que esperam e os que venceram sem confirmação)
    resumo_pix = doacao_online.resumo(db)
    pix_do_site = {"a_conferir": resumo_pix["a_conferir"], "vencidos": resumo_pix["expiradas"]}

    # mensalidades em atraso: só contagens e a soma do que falta pagar, sem nome
    em_atraso = db.query(
        func.count(TituloFinanceiro.id_titulo), func.count(func.distinct(TituloFinanceiro.id_associado)),
        func.coalesce(func.sum(TituloFinanceiro.saldo_devedor), 0),
    ).filter(
        TituloFinanceiro.tipo_titulo == "A Receber", TituloFinanceiro.status == "Pendente", TituloFinanceiro.id_plano_contribuicao.isnot(None),
        TituloFinanceiro.data_vencimento < inicio_de_hoje,
    ).one()
    mensalidades_em_atraso = {"titulos": em_atraso[0], "associados": em_atraso[1], "soma": Decimal(em_atraso[2] or 0)}

    # contas a pagar vencidas e a mais antiga delas
    filtro_a_pagar = (
        TituloFinanceiro.tipo_titulo == "A Pagar", TituloFinanceiro.status == "Pendente", TituloFinanceiro.data_vencimento < inicio_de_hoje,
    )
    total_a_pagar, soma_a_pagar = db.query(
        func.count(TituloFinanceiro.id_titulo), func.coalesce(func.sum(TituloFinanceiro.saldo_devedor), 0),
    ).filter(*filtro_a_pagar).one()
    mais_antiga = (
        db.query(TituloFinanceiro).filter(*filtro_a_pagar).order_by(TituloFinanceiro.data_vencimento, TituloFinanceiro.id_titulo).first()
    )
    a_pagar_vencidas = {
        "total": total_a_pagar, "soma": Decimal(soma_a_pagar or 0),
        "mais_antiga": {
            "id_titulo": mais_antiga.id_titulo, "descricao": mais_antiga.descricao,
            "fornecedor": (
                db.query(Fornecedor.razao_social).filter(Fornecedor.id_fornecedor == mais_antiga.id_fornecedor).scalar()
                if mais_antiga.id_fornecedor else None
            ),
            "valor": mais_antiga.saldo_devedor, "vencimento": mais_antiga.data_vencimento.date().isoformat(),
        } if mais_antiga else None,
    }

    # reembolsos esperando decisão, tirando os que esta pessoa não pode decidir (pediu ou recebe)
    meu_associado = db.query(Associado.id_associado).filter(Associado.id_usuario == id_usuario).scalar()
    reembolsos = db.query(func.count(ReembolsoDespesa.id_reembolso)).filter(
        ReembolsoDespesa.status == "Solicitado",
        or_(ReembolsoDespesa.id_usuario_solicitante.is_(None), ReembolsoDespesa.id_usuario_solicitante != id_usuario),
    )
    if meu_associado:
        reembolsos = reembolsos.filter(ReembolsoDespesa.id_associado != meu_associado)
    reembolsos_para_decidir = {"total": reembolsos.scalar() or 0}

    # perguntas do Conselho Fiscal sem resposta da tesouraria; a mais antiga diz para onde ir (a Auditoria do mês dela ou o Conselho Fiscal)
    total_perguntas = (
        db.query(func.count(QuestionamentoLancamento.id_questionamento)).filter(QuestionamentoLancamento.status == ABERTO).scalar() or 0
    )
    mes_mais_antigo, da_auditoria = None, False
    if total_perguntas:
        mais_antiga_pergunta = (
            db.query(QuestionamentoLancamento.id_questionamento, TituloFinanceiro.data_vencimento)
            .join(TituloFinanceiro, TituloFinanceiro.id_titulo == QuestionamentoLancamento.id_titulo)
            .filter(QuestionamentoLancamento.status == ABERTO)
            .order_by(QuestionamentoLancamento.criado_em, QuestionamentoLancamento.id_questionamento)
            .first()
        )
        if mais_antiga_pergunta is not None:
            id_pergunta, vencimento = mais_antiga_pergunta
            mes_mais_antigo = vencimento.strftime("%Y-%m") if vencimento else None
            da_auditoria = (
                db.query(AuditoriaDeTitulo.id_auditoria).filter(AuditoriaDeTitulo.id_questionamento == id_pergunta).first() is not None
            )
    perguntas_sem_resposta = {"total": total_perguntas, "mes_mais_antigo": mes_mais_antigo, "da_auditoria": da_auditoria}

    # o extrato do mês passado ainda sem fechar, por conta ativa (a conferência do saldo com o banco, em Conciliação bancária)
    mes_passado = (hoje.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    fechadas = {
        id_conta for (id_conta,) in db.query(FechamentoMensal.id_conta_financeira).filter(FechamentoMensal.competencia == mes_passado).all()
    }
    abertas = [
        nome for id_conta_financeira, nome in (
            db.query(ContaFinanceira.id_conta_financeira, PlanoDeContas.descricao_conta)
            .join(PlanoDeContas, PlanoDeContas.id_conta == ContaFinanceira.id_conta)
            .filter(ContaFinanceira.ativo.is_(True))
            .order_by(PlanoDeContas.descricao_conta).all()
        )
        if id_conta_financeira not in fechadas
    ]
    extrato_sem_fechar = {"competencia": mes_passado, "contas": len(abertas), "nomes": abertas}

    return {
        "hoje": hoje.isoformat(),
        "compras_para_aprovar": compras_para_aprovar,
        "pix_do_site": pix_do_site,
        "mensalidades_em_atraso": mensalidades_em_atraso,
        "a_pagar_vencidas": a_pagar_vencidas,
        "reembolsos_para_decidir": reembolsos_para_decidir,
        "perguntas_sem_resposta": perguntas_sem_resposta,
        "extrato_sem_fechar": extrato_sem_fechar,
        # os números ao lado das telas no menu do módulo (a chave é a `pendencia` do item em painel/src/lib/modulos.ts)
        "contadores": {
            "compras": compras_para_aprovar["total"], "doacoes": pix_do_site["a_conferir"], "reembolsos": reembolsos_para_decidir["total"],
            "conciliacao": extrato_sem_fechar["contas"],
        },
    }
