"""v3.6 (FASE 3) - demonstrativos financeiros e prestação de contas do exercício. Segue o mesmo
padrão de autenticação/auditoria de todo o financeiro (`exigir_permissao("financeiro")`,
`registrar_auditoria` na geração da prestação de contas - os demais relatórios são só leitura)."""
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.database import get_db
from app.schemas.relatorios import PrestacaoDeContasCriar
from app.security import exigir_alguma_permissao, exigir_permissao
from app.services import contas_publicas, documentos_institucionais, relatorio_anual, relatorios

router = APIRouter()
# os mesmos limites de quem abre um exercício: um ano fora disso não existe no sistema, e é recusado com 422 antes de virar data
_AnoNoEndereco = Annotated[int, Path(ge=2000, le=2200)]
_permissao_financeiro = exigir_permissao("financeiro")
# v5.7e: quem audita (Conselho Fiscal) LÊ os relatórios; gerar a prestação de contas continua só de quem opera
_permissao_leitura_financeira = exigir_alguma_permissao("financeiro", "financeiro_auditar")
# v6.3b: preparar as contas para o site é de quem prepara documentos (a secretaria: ela também envia para revisão); a aprovação da publicação é de outra
# pessoa (aprovar_publicacao). Os números vêm dos lançamentos: ninguém digita nada.
_permissao_contas_no_site = exigir_permissao("documentos")


def _ip_origem(request: Request) -> str:
    return request.client.host if request.client else None


def _parse_data(valor: str, nome_campo: str) -> datetime:
    try:
        return datetime.fromisoformat(valor)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"'{nome_campo}' inválido - use o formato AAAA-MM-DD.")


@router.get("/api/relatorios/balancete", summary="Balancete por período (saldo anterior + movimento do período + saldo atual, por conta)")
def balancete_endpoint(data_inicio: str, data_fim: str, db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira)):
    return relatorios.balancete_por_periodo(db, data_inicio=_parse_data(data_inicio, "data_inicio"), data_fim=_parse_data(data_fim, "data_fim"))


@router.get("/api/relatorios/receitas-despesas", summary="Receitas x despesas do período, por conta")
def receitas_despesas_endpoint(
    data_inicio: str, data_fim: str, id_conta_financeira: Optional[int] = None, id_centro_custo: Optional[int] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira),
):
    return relatorios.receitas_e_despesas_por_conta(
        db, data_inicio=_parse_data(data_inicio, "data_inicio"), data_fim=_parse_data(data_fim, "data_fim"),
        id_conta_financeira=id_conta_financeira, id_centro_custo=id_centro_custo,
    )


@router.get("/api/relatorios/receitas-despesas-por-centro-custo", summary="Receitas x despesas do período, por centro de custo")
def receitas_despesas_por_centro_custo_endpoint(
    data_inicio: str, data_fim: str, id_conta_financeira: Optional[int] = None, id_centro_custo: Optional[int] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira),
):
    return relatorios.receitas_e_despesas_por_centro_custo(
        db, data_inicio=_parse_data(data_inicio, "data_inicio"), data_fim=_parse_data(data_fim, "data_fim"),
        id_conta_financeira=id_conta_financeira, id_centro_custo=id_centro_custo,
    )


@router.get("/api/relatorios/inadimplencia", summary="Relatório de inadimplência (associados com título vencido)")
def inadimplencia_endpoint(db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira)):
    return relatorios.relatorio_inadimplencia(db)


@router.get("/api/relatorios/extrato-conta-financeira/{id_conta_financeira}", summary="Extrato de uma Conta Financeira (movimentos + saldo corrente)")
def extrato_conta_financeira_endpoint(
    id_conta_financeira: int, data_inicio: Optional[str] = None, data_fim: Optional[str] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira),
):
    return relatorios.extrato_conta_financeira(
        db, id_conta_financeira=id_conta_financeira,
        data_inicio=_parse_data(data_inicio, "data_inicio") if data_inicio else None,
        data_fim=_parse_data(data_fim, "data_fim") if data_fim else None,
    )


@router.get("/api/relatorios/por-projeto", summary="Receitas x despesas do período, por projeto (via centro de custo vinculado)")
def relatorio_por_projeto_endpoint(
    data_inicio: str, data_fim: str, id_conta_financeira: Optional[int] = None, id_centro_custo: Optional[int] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira),
):
    return relatorios.relatorio_por_projeto(
        db, data_inicio=_parse_data(data_inicio, "data_inicio"), data_fim=_parse_data(data_fim, "data_fim"),
        id_conta_financeira=id_conta_financeira, id_centro_custo=id_centro_custo,
    )


def _serializar_prestacao(p) -> dict:
    return {
        "id_prestacao": p.id_prestacao, "ano_exercicio": p.ano_exercicio, "versao": p.versao,
        "conteudo": p.conteudo, "id_parecer": p.id_parecer, "gerada_em": p.gerada_em,
    }


@router.get("/api/prestacoes-de-contas/", summary="Listar Prestações de Contas (histórico de versões por exercício)")
def listar_prestacoes_endpoint(ano_exercicio: Optional[int] = None, db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira)):
    return [_serializar_prestacao(p) for p in relatorios.listar_prestacoes_de_contas(db, ano_exercicio=ano_exercicio)]


@router.post("/api/prestacoes-de-contas/", summary="Gerar nova versão da Prestação de Contas de um exercício")
def gerar_prestacao_endpoint(dados: PrestacaoDeContasCriar, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_financeiro)):
    prestacao = relatorios.gerar_prestacao_de_contas(db, ano_exercicio=dados.ano_exercicio, id_usuario=usuario.id_usuario)
    registrar_auditoria(
        db, usuario, "prestacoes_de_contas", "CREATE", id_registro_afetado=prestacao.id_prestacao,
        dados_depois={"ano_exercicio": prestacao.ano_exercicio, "versao": prestacao.versao},
        ip_origem=_ip_origem(request),
    )
    return _serializar_prestacao(prestacao)


# ==========================================
# v6.3b - AS CONTAS DO EXERCÍCIO NO SITE (depois da aprovação em Assembleia)
# ==========================================
@router.get("/api/prestacoes-de-contas/{ano}/no-site", summary="As contas do exercício no site: aprovadas pela Assembleia? há documento em preparo ou publicado?")
def contas_no_site(ano: _AnoNoEndereco, db: Session = Depends(get_db), _usuario=Depends(_permissao_contas_no_site)):
    return contas_publicas.situacao_no_site(db, ano)


@router.post("/api/prestacoes-de-contas/{ano}/publicar-no-site", summary="Preparar as contas do exercício para o site (gerado dos lançamentos; só depois da aprovação em Assembleia)")
def preparar_contas_no_site(ano: _AnoNoEndereco, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_contas_no_site)):
    doc, acao = contas_publicas.preparar(db, usuario, ano)
    if acao != "JA_EM_REVISAO":
        registrar_auditoria(
            db, usuario, "documentos_institucionais", acao, id_registro_afetado=doc.id_documento, ip_origem=_ip_origem(request),
            dados_depois={"titulo": doc.titulo, "tipo": doc.tipo, "ano": doc.ano, "versao": doc.versao, "gerado_pelo_sistema": True},
        )
    return {"id_documento": doc.id_documento, "situacao": doc.situacao, "versao": doc.versao}


# ==========================================
# v6.3c - O RELATÓRIO ANUAL DE ATIVIDADES (números do sistema + apresentação da secretaria)
# ==========================================
class ApresentacaoDoRelatorio(BaseModel):
    apresentacao: str = Field(max_length=relatorio_anual.TAMANHO_MAXIMO_DA_APRESENTACAO + 1000)


@router.get("/api/relatorios-anuais/{ano}/no-site", summary="O relatório anual no site: o ano já acabou? há documento em preparo ou publicado?")
def relatorio_anual_no_site(ano: _AnoNoEndereco, db: Session = Depends(get_db), _usuario=Depends(_permissao_contas_no_site)):
    return relatorio_anual.situacao_no_site(db, ano)


@router.post("/api/relatorios-anuais/{ano}/preparar", summary="Montar o relatório anual de atividades (números do sistema; só de ano encerrado)")
def preparar_relatorio_anual(ano: _AnoNoEndereco, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_contas_no_site)):
    doc, acao = relatorio_anual.preparar(db, usuario, ano)
    if acao != "JA_EM_REVISAO":
        registrar_auditoria(
            db, usuario, "documentos_institucionais", acao, id_registro_afetado=doc.id_documento, ip_origem=_ip_origem(request),
            dados_depois={"titulo": doc.titulo, "tipo": doc.tipo, "ano": doc.ano, "versao": doc.versao, "gerado_pelo_sistema": True},
        )
    return {"id_documento": doc.id_documento, "situacao": doc.situacao, "versao": doc.versao}


@router.put("/api/relatorios-anuais/{ano}/apresentacao", summary="Escrever a apresentação da diretoria no relatório anual em rascunho (conferida como o resto)")
def escrever_apresentacao(ano: _AnoNoEndereco, dados: ApresentacaoDoRelatorio, request: Request, db: Session = Depends(get_db), usuario=Depends(_permissao_contas_no_site)):
    doc, novos, corpo, sha256 = relatorio_anual.conferir_apresentacao(db, ano, dados.apresentacao)
    # quem escreveu esta apresentação fica na Auditoria ANTES do texto ser gravado (e por isso não aprova a publicação desta versão); o SHA-256 diz o
    # que foi escrito. Se a Auditoria falhar, o texto não é gravado.
    registrar_auditoria(
        db, usuario, "documentos_institucionais", relatorio_anual.ACAO_APRESENTACAO, id_registro_afetado=doc.id_documento, ip_origem=_ip_origem(request),
        dados_depois={"ano": doc.ano, "versao": doc.versao, "caracteres": len(novos["apresentacao"]), "sha256": sha256},
    )
    documentos_institucionais.gravar_texto_gerado(db, doc, corpo, novos)
    return {"id_documento": doc.id_documento, "situacao": doc.situacao, "versao": doc.versao}


# ==========================================
# v9.6c - O PAINEL DE GRÁFICOS DOS RELATÓRIOS E O MODO APRESENTAÇÃO
# ==========================================
@router.get("/api/financeiro/painel", summary="Os números e os gráficos dos Relatórios do Financeiro e do Modo apresentação: só somas e contagens, nenhum nome")
def painel_financeiro_endpoint(
    de: Optional[str] = None, ate: Optional[str] = None, id_conta_financeira: Optional[int] = None, id_centro_custo: Optional[int] = None,
    db: Session = Depends(get_db), _usuario=Depends(_permissao_leitura_financeira),
):
    """Leitura de quem opera (`financeiro`) e de quem só audita (`financeiro_auditar`, o Conselho Fiscal), como os relatórios em tabela. Os meses
    `de` e `ate` (AAAA-MM; sem eles, os últimos 6 meses), a conta financeira e o centro de custo filtram; o que está em atraso é sempre o de hoje.
    O que cada número significa está em `app/services/painel_financeiro.py`."""
    from app.services import painel_financeiro

    return painel_financeiro.painel(db, de=de, ate=ate, id_conta_financeira=id_conta_financeira, id_centro_custo=id_centro_custo)
