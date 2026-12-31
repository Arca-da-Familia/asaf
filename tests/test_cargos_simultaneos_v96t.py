"""v9.6t - o que só o Postgres prova (o SQLite escreve uma requisição por vez): duas pessoas registrando ou encerrando mandato ao mesmo tempo, a rajada
de senhas erradas pela porta de verdade e a dispensa do segundo passo pelo nome do banco. Roda no `validar-postgres.yml`; no SQLite, é pulado."""
import threading

import pytest
from fastapi.testclient import TestClient

from app.database import engine
from app.main import app
from app.models.associados import Associado
from app.models.core import Usuario
from app.models.pessoas import Pessoa
from tests.apoio_mandatos import dar_posse_direto, nova_pessoa
from tests.test_cargos_v96t import _encerrar, _encerrar_direto, _registrar, _vigentes, cargos  # noqa: F401
from tests.test_pessoas import _cpf_unico

pytestmark = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a corrida só existe no Postgres")


def _ao_mesmo_tempo(*pedidos) -> list:
    """Cada pedido num fio e num cliente próprios, todos largando juntos."""
    largada, respostas = threading.Barrier(len(pedidos)), [None] * len(pedidos)

    def fazer(i, pedido):
        cliente = TestClient(app)
        largada.wait()
        respostas[i] = pedido(cliente)

    fios = [threading.Thread(target=fazer, args=(i, p)) for i, p in enumerate(pedidos)]
    [f.start() for f in fios], [f.join() for f in fios]
    return respostas


@pytest.mark.parametrize("volta", range(5))
def test_duas_posses_ao_mesmo_tempo_no_mesmo_cargo_so_uma_entra(db, cargos, volta):  # noqa: F811
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    um, outro = nova_pessoa(db)[0].id_associado, nova_pessoa(db)[0].id_associado
    respostas = _ao_mesmo_tempo(
        lambda c: _registrar(c, cargos["PRESIDENTE"][1], um, "TESOUREIRO"), lambda c: _registrar(c, cargos["SECRETARIO"][1], outro, "TESOUREIRO"),
    )
    assert sorted(r.status_code for r in respostas) == [200, 409], [r.text for r in respostas]
    assert len(_vigentes(db, "TESOUREIRO")) == 1


@pytest.mark.parametrize("volta", range(5))
def test_dois_encerramentos_do_presidente_ao_mesmo_tempo_deixam_um_so_presidente(db, cargos, volta):  # noqa: F811
    um, outro = nova_pessoa(db)[0].id_associado, nova_pessoa(db)[0].id_associado
    id_mandato = cargos["PRESIDENTE"][2]
    respostas = _ao_mesmo_tempo(
        lambda c: _encerrar(c, cargos["PRESIDENTE"][1], id_mandato, quem_assume={"id_associado": um, "forma": "ELEITO"}),
        lambda c: _encerrar(c, cargos["SECRETARIO"][1], id_mandato, quem_assume={"id_associado": outro, "forma": "ELEITO"}),
    )
    codigos = sorted(r.status_code for r in respostas)
    # quem chega depois é recusado: o Secretário porque o mandato já se encerrou (400); o Presidente porque já não é (403)
    assert codigos in ([200, 400], [200, 403]), [r.text for r in respostas]
    presidentes = _vigentes(db, "PRESIDENTE")
    assert len(presidentes) == 1 and presidentes[0].id_associado in (um, outro)


def test_quem_perdeu_o_cargo_enquanto_esperava_a_vez_nao_registra(db, cargos):  # noqa: F811
    """O 1º Secretário manda registrar no instante em que o Presidente encerra o mandato dele: a conferência vem depois da fila."""
    novo = nova_pessoa(db)[0].id_associado
    _encerrar_direto(db, cargos["TESOUREIRO"][2])
    encerrou, registrou = _ao_mesmo_tempo(
        lambda c: _encerrar(c, cargos["PRESIDENTE"][1], cargos["SECRETARIO"][2]), lambda c: _registrar(c, cargos["SECRETARIO"][1], novo, "TESOUREIRO"),
    )
    assert encerrou.status_code == 200 and registrou.status_code in (200, 403), (encerrou.text, registrou.text)
    assert len(_vigentes(db, "TESOUREIRO")) == (1 if registrou.status_code == 200 else 0)


def test_numa_rajada_de_senhas_erradas_so_cinco_sao_conferidas(db):
    associado, _ = nova_pessoa(db)
    cpf = _cpf_unico()
    db.get(Pessoa, db.get(Associado, associado.id_associado).id_pessoa).cpf = cpf
    db.commit()
    respostas = _ao_mesmo_tempo(*[lambda c: c.post("/auth/login", json={"cpf": cpf, "senha": "SenhaErrada12345"})] * 12)
    codigos = [r.status_code for r in respostas]
    assert codigos.count(401) == 5 and codigos.count(429) == 7, codigos
    db.expire_all()
    assert not db.get(Usuario, associado.id_usuario).tentativas_falhas, "a espera é da origem, não da conta"


def test_o_nome_do_banco_vem_do_postgres_e_so_a_homologacao_dispensa_o_segundo_passo_do_cargo(db):
    from app.security import BANCO_DE_HOMOLOGACAO, _nome_do_banco, segundo_passo_obrigatorio

    assert _nome_do_banco(db) == engine.url.database
    associado, _ = nova_pessoa(db, mfa=False)
    id_mandato = dar_posse_direto(db, associado.id_associado, "CONSELHO_FISCAL")
    try:
        assert segundo_passo_obrigatorio(db, db.get(Usuario, associado.id_usuario)) is (engine.url.database != BANCO_DE_HOMOLOGACAO)
    finally:
        _encerrar_direto(db, id_mandato)
