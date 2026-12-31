"""Infraestrutura de teste do backend (v0.3, achado do Ponto de Revisão FASE 0/v0.3): antes
disso, TODA verificação de v0.3.1-v0.3.5 (e de fato de todo o projeto) era manual via curl,
nunca virou suíte repetível - `pytest` estava instalado desde sempre em requirements-dev.txt
mas nenhum teste de backend existia. Isso viola o item 2 do checklist padrão de revisão (seção
4.1 do PLANO_PROJETO.md): "testes automatizados existem e passam contra dado/ambiente real".

Estratégia: um processo de banco SQLite por sessão de teste (arquivo descartável, apagado antes
de importar `app.main` - os seeds/preparar_banco rodam na importação do módulo, então
DATABASE_URL/JWT_SECRET precisam existir ANTES do primeiro `import app.main` em qualquer teste).
Não é isolamento perfeito por teste (sem rollback por transação) - cada teste usa CPF/chave
únicos pra não colidir com outro; suficiente para o estágio atual do projeto, sem construir
máquina de savepoint que ninguém pediu ainda.
"""
import os
import uuid
from pathlib import Path

_DB_PATH = Path(__file__).parent / "test_asaf.db"
if _DB_PATH.exists():
    _DB_PATH.unlink()

# Por padrão a suíte roda em SQLite descartável. Com ASAF_TESTE_DATABASE_URL (um Postgres VAZIO, já com
# `alembic upgrade head` aplicado e RUN_DB_MIGRATION=false) ela roda contra Postgres de verdade - é o que
# o workflow `validar-postgres.yml` faz. Motivo (achado de 2026-10-02): o SQLAlchemy 2.1 trocou o driver
# padrão do `postgresql://` e a suíte em SQLite passou verde enquanto a API não subiria em produção.
os.environ["DATABASE_URL"] = os.environ.get("ASAF_TESTE_DATABASE_URL") or f"sqlite:///{_DB_PATH.as_posix()}"
os.environ["JWT_SECRET"] = "segredo-de-teste-pytest-nao-usar-em-producao"

import tempfile

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import event

from app.database import engine as _engine_dos_testes

# SQLite não confere chave estrangeira por padrão e o Postgres de produção confere: erro de chave estrangeira passava na suíte e quebrava
# (erro 500) só no ambiente de verdade — foi assim com a mesclagem de pessoas (v5.4c). Aqui o SQLite passa a conferir como o Postgres.
if _engine_dos_testes.dialect.name == "sqlite":

    @event.listens_for(_engine_dos_testes, "connect")
    def _ligar_chave_estrangeira(conexao, _registro):
        conexao.execute("PRAGMA foreign_keys=ON")


from app.main import app
from app.services import armazenamento, contribuicoes

# Os testes de cobrança usam anos distantes (2079 a 2099), um por teste, para não se misturarem; a trava de verdade é provada em
# tests/test_correcao_cobranca.py, que devolve o valor de produção.
contribuicoes.ANOS_EM_VOLTA_DE_HOJE = 100
# ... e o mês em que o sistema começa a cobrar fica antes de todos eles (a trava é provada em tests/test_inicio_da_cobranca.py)
from app.database import SessaoLocal as _SessaoDosTestes
from app.models.core import ConfiguracaoInstitucional as _Configuracao

with _SessaoDosTestes() as _sessao:
    _sessao.query(_Configuracao).filter(_Configuracao.chave_configuracao == "INICIO_DA_COBRANCA").update({"valor_configuracao": "1900-01"})
    _sessao.commit()

# Uploads de teste vão para uma pasta temporária descartável (não poluem `uploads/` do repositório).
# O backend de verdade (Blob) é coberto em tests/test_armazenamento.py com um cliente falso.
armazenamento.configurar(armazenamento.ArmazenamentoLocal(tempfile.mkdtemp(prefix="asaf-uploads-teste-")))

_client = TestClient(app)


@pytest.fixture(scope="session")
def client():
    return _client


def _cpf_unico() -> str:
    """CPF de teste sem validação de dígito verificador real (bootstrap-admin não exige -
    ver BootstrapAdminRequest) - só precisa ser único por teste."""
    return str(uuid.uuid4().int)[:11]


@pytest.fixture(scope="session")
def admin_token(client):
    """Um único admin (Presidente) criado uma vez por sessão de teste via bootstrap-admin -
    reaproveitado por todo teste que precisar de permissão administrativa. bootstrap-admin só
    funciona uma vez por banco (trava de segurança real, testada em separado), por isso é
    session-scoped, não per-test."""
    from tests.apoio_auth import token_admin

    return token_admin(client)


@pytest.fixture(scope="session", autouse=True)
def _admin_garantido_desde_o_inicio(client):
    """O `bootstrap-admin` só funciona num banco sem NENHUM usuário: cria o administrador antes de qualquer teste, para que um teste que
    crie usuário primeiro (ou que use `cabecalho_admin` sem pedir o fixture) nunca feche essa janela."""
    from tests.apoio_auth import token_admin

    token_admin(client)
    from tests.apoio_ripd import aprovar_relatorio_do_atendimento_social

    aprovar_relatorio_do_atendimento_social()


@pytest.fixture()
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# os anos, além do de hoje e do anterior, em que algum teste lança no livro-caixa: 2016 e 2024 (contas de um ano encerrado), 2083 e 2097 (receita a reconhecer de
# competências inventadas). O ano SEGUINTE ao de hoje fica fora de propósito: quem lançar nele por engano tem de ser recusado.
ANOS_COM_EXERCICIO = (2016, 2024, 2083, 2097)


@pytest.fixture(scope="session")
def exercicio_financeiro_aberto(client):
    """v3.0 - todo lançamento no livro-caixa (baixa de título, estorno) exige o exercício contábil do ANO DELE aberto. Abre direto no banco os anos que a
    suíte usa (o de hoje, o anterior e os de ANOS_COM_EXERCICIO): pela rota só dois anos vizinhos ficam abertos juntos. Devolve o ano de hoje."""
    from app.database import SessaoLocal
    from app.models.financeiro import Exercicio
    from app.services.contabilidade import data_de_competencia

    sessao = SessaoLocal()
    try:
        hoje = data_de_competencia(sessao).year
        existentes = {ano for (ano,) in sessao.query(Exercicio.ano).all()}
        sessao.add_all([Exercicio(ano=ano, status="Aberto") for ano in {hoje - 1, hoje, *ANOS_COM_EXERCICIO} if ano not in existentes])
        sessao.commit()
    finally:
        sessao.close()
    return hoje


@pytest.fixture()
def db():
    """Sessão direta pro banco de teste - usada só quando o teste precisa manipular algo que
    nenhum endpoint HTTP expõe ainda (ex.: v1.6, criar uma Pessoa pura sem nenhum Papel, pra
    testar voluntário/funcionário que nunca chegou a ser associado)."""
    from app.database import SessaoLocal

    sessao = SessaoLocal()
    try:
        yield sessao
    finally:
        sessao.close()
