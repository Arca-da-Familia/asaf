"""O mês em que o sistema começa a cobrar (janeiro/2027): a associação começa do zero, e nenhum mês anterior é cobrado, nem pela tela, nem pela prévia, nem pelo
pagamento antecipado, nem pela rotina do dia 1. O mês é uma regra do sistema (INICIO_DA_COBRANCA): o banco de teste usa um mais antigo."""
from datetime import datetime
from itertools import count

import pytest

from app.services import contribuicoes
from tests.test_catalogos_permissao import _criar_usuario_com_permissao, _headers
from tests.test_cobranca_periodicidade import _contas, _do, _plano, _titulos
from tests.test_situacao import _criar_associado

LOTE, BLOCO, MESES = "/api/contribuicoes/gerar-cobrancas/", "/api/titulos/gerar-cobranca-bloco", "/api/contribuicoes/meses-de-cobranca"
REGRA = "/api/configuracoes/INICIO_DA_COBRANCA"
SUFIXOS = count(7500)  # o código das contas não se repete no banco dos testes


@pytest.fixture
def comeca_em(client, auth_headers):
    """Muda a regra pela rota da tela "Regras do sistema" e devolve a que estava."""
    antes = client.get(REGRA, headers=auth_headers).json()["valor"]
    yield lambda mes: client.put(REGRA, json={"valor": mes}, headers=auth_headers)
    client.put(REGRA, json={"valor": antes}, headers=auth_headers)


@pytest.fixture
def antigo(client, auth_headers):
    """Associado antigo, com um plano que vale nos anos distantes dos testes."""
    receita, _ = _contas(client, auth_headers, str(next(SUFIXOS)))
    categoria = f"CategoriaInicio{receita}"
    plano = _plano(client, auth_headers, categoria=categoria, periodicidade="Mensal", valor=100, conta_receita=receita)
    return _criar_associado(client, categoria=categoria, data_admissao="2015-03-31")["id_associado"], plano


def test_a_regra_nasce_em_janeiro_de_2027():
    assert contribuicoes.INICIO_DA_COBRANCA_PADRAO == "2027-01"


def test_mes_anterior_ao_inicio_nao_e_cobrado_nem_na_previa(client, auth_headers, db, antigo, comeca_em):
    pessoa, plano = antigo
    assert comeca_em("2089-03").status_code == 200
    for confirmar in (False, True):
        r = client.post(LOTE, json={"competencia": "2089-02", "confirmar": confirmar}, headers=auth_headers)
        assert r.status_code == 400 and "começa em 03/2089" in r.json()["detail"], r.text
    r = client.post(BLOCO, json={"id_associado": pessoa, "id_plano_contribuicao": plano, "competencia_inicio": "2089-01"}, headers=auth_headers)
    assert r.status_code == 400 and "começa em 03/2089" in r.json()["detail"], r.text
    assert _titulos(db, pessoa) == []
    marco = client.post(LOTE, json={"competencia": "2089-03"}, headers=auth_headers).json()
    assert _do(marco, pessoa), "o mês do início é o primeiro cobrado"


def test_regra_em_branco_vale_janeiro_de_2027(client, auth_headers, comeca_em):
    comeca_em("")
    r = client.post(LOTE, json={"competencia": "2026-12"}, headers=auth_headers)
    assert r.status_code == 400 and "começa em 01/2027" in r.json()["detail"], r.text
    assert client.post(LOTE, json={"competencia": "2027-01"}, headers=auth_headers).status_code == 200


def test_a_regra_so_aceita_um_mes_de_verdade(comeca_em):
    for errado in ("janeiro", "2027", "2027-13", "2027-00", "2027-1", "2027-01-01", "01/2027"):
        assert comeca_em(errado).status_code == 422, errado


def test_a_tela_recebe_os_meses_que_da_para_cobrar(client, auth_headers, db, monkeypatch, comeca_em):
    monkeypatch.setattr(contribuicoes, "ANOS_EM_VOLTA_DE_HOJE", 1)
    ano = datetime.utcnow().year
    comeca_em(f"{ano}-05")
    meses = client.get(MESES, headers=auth_headers).json()["meses"]
    assert (meses[0], meses[1], meses[-1], len(meses)) == (f"{ano}-05", f"{ano}-06", f"{ano + 1}-12", 20)
    comeca_em("1990-01")
    assert client.get(MESES, headers=auth_headers).json()["meses"][0] == f"{ano - 1}-01", "nunca antes do que a geração aceita"
    assert client.get(MESES, headers=_headers(_criar_usuario_com_permissao(db, "associados"))).status_code == 403
    assert client.get(MESES).status_code in (401, 403)


def test_as_rotinas_nao_cobram_nem_acusam_falta_antes_do_inicio(monkeypatch, capsys, antigo, comeca_em):
    from scripts import conferir_cobranca_do_mes, tarefa_mensal_financeiro

    class Relogio(datetime):
        @classmethod
        def utcnow(cls):
            return cls(2089, 2, 5, 12, 0)

    comeca_em("2089-03")
    monkeypatch.setattr(tarefa_mensal_financeiro, "datetime", Relogio)
    monkeypatch.setattr(conferir_cobranca_do_mes.comunicacao, "hoje", lambda: Relogio.utcnow().date())
    assert conferir_cobranca_do_mes.main() == 0
    assert tarefa_mensal_financeiro.main() == 0
    assert capsys.readouterr().out.count("a cobrança pelo sistema começa em 03/2089") == 2
