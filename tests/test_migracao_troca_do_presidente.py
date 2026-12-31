"""A migração e9a1c3d5f7b2 só roda na homologação e na produção. Aqui ela é EXECUTADA num SQLite temporário e o resultado é comparado com o MODELO: a tabela
`trocas_da_presidencia`, com uma troca à espera por vez, e as colunas novas de `mandatos` e `usuarios`. Só acrescenta: o mandato que já existe fica igual."""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations

import app.models  # noqa: F401
from app.database import Base

_CAMINHO = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "e9a1c3d5f7b2_troca_do_presidente_e_renuncia.py"
_TABELA = "trocas_da_presidencia"
_COLUNAS = {"mandatos.declaracao_de_renuncia", "mandatos.interino", "usuarios.acesso_desde", "usuarios.id_usuario_deu_acesso"}
_UM_MANDATO = ("INSERT INTO mandatos (id_mandato, id_associado, orgao_codigo, cargo_codigo, data_inicio, data_fim_previsto) "
               "VALUES (1, 1, 'DIRETORIA_EXECUTIVA', 'PRESIDENTE', '2026-01-15 00:00:00', '2030-01-15 00:00:00')")


def _carregar():
    especificacao = importlib.util.spec_from_file_location("migracao_troca_do_presidente", _CAMINHO)
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


def _rodar(motor, funcao):
    with motor.begin() as conexao:
        with Operations.context(MigrationContext.configure(conexao)):
            funcao()


def _banco_antes():
    """O modelo inteiro sem o que a migração cria (a volta é o próprio `downgrade`), com um mandato que já existia."""
    motor = sa.create_engine("sqlite://")
    Base.metadata.create_all(motor)
    _rodar(motor, _carregar().downgrade)
    with motor.begin() as conexao:
        conexao.execute(sa.text(_UM_MANDATO))
    return motor


def _colunas(motor):
    return {f"{t}.{c['name']}" for t in ("mandatos", "usuarios") for c in sa.inspect(motor).get_columns(t)}


def test_a_migracao_cria_exatamente_o_que_o_modelo_descreve_e_nao_toca_no_que_existe():
    motor = _banco_antes()
    assert _TABELA not in sa.inspect(motor).get_table_names() and not _COLUNAS & _colunas(motor)
    _rodar(motor, _carregar().upgrade)
    assert _COLUNAS <= _colunas(motor)
    with motor.connect() as conexao:
        diferencas = [d for item in compare_metadata(MigrationContext.configure(conexao), Base.metadata) for d in (item if isinstance(item, list) else [item])]
        assert [repr(d) for d in diferencas if _TABELA in repr(d) or any(c.split(".")[1] in repr(d) for c in _COLUNAS)] == []
        assert conexao.execute(sa.text("SELECT cargo_codigo, declaracao_de_renuncia, interino FROM mandatos")).all() == [("PRESIDENTE", None, 0)]


def test_o_banco_aceita_uma_troca_a_espera_por_vez_e_quantas_ja_decididas_houver():
    motor = _banco_antes()
    _rodar(motor, _carregar().upgrade)
    nova = sa.text("INSERT INTO trocas_da_presidencia (motivo, id_associado_que_assume, forma, id_usuario_pediu, pedida_em, situacao) "
                   "VALUES ('Eleição', 1, 'ELEITO', 1, '2026-12-31 12:00:00', :situacao)")
    with motor.begin() as conexao:
        for situacao in ("CONFIRMADA", "CONFIRMADA", "CANCELADA", "AGUARDANDO"):
            conexao.execute(nova, {"situacao": situacao})
    with pytest.raises(sa.exc.IntegrityError), motor.begin() as conexao:
        conexao.execute(nova, {"situacao": "AGUARDANDO"})


def test_o_downgrade_volta_ao_que_era():
    motor = _banco_antes()
    tabelas, colunas = set(sa.inspect(motor).get_table_names()), _colunas(motor)
    _rodar(motor, _carregar().upgrade)
    _rodar(motor, _carregar().downgrade)
    assert set(sa.inspect(motor).get_table_names()) == tabelas and _colunas(motor) == colunas
