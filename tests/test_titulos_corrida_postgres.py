"""v9.6d - o mesmo envio chegando ao mesmo tempo em duas réplicas da API. Só roda contra o Postgres (o fluxo `validar-postgres.yml`, ou a suíte com
ASAF_TESTE_DATABASE_URL): a trava entre as réplicas é do banco, e o SQLite não a tem."""
import contextlib
import uuid

import pytest

from app.database import engine
from app.models.core import AuditLog
from app.models.financeiro import LancamentoContabil, TituloFinanceiro
from app.services import titulos as titulos_service
from tests.test_antifraude import _criar_conta
from tests.test_razao_corrida_postgres import _enviar, _juntos
from tests.test_registrar_saida import _anexo, _hoje

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != "postgresql", reason="a trava entre réplicas só existe no Postgres"),
    pytest.mark.usefixtures("exercicio_financeiro_aberto"),
]


@pytest.fixture(autouse=True)
def como_em_replicas_separadas(monkeypatch):
    """A trava da memória só vale dentro de um processo: sem ela, sobra a do banco, que é a única que duas réplicas dividem."""
    monkeypatch.setattr(titulos_service, "_TRAVA_DO_ENVIO", contextlib.nullcontext())


@pytest.fixture
def contas(client, auth_headers):
    return _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Receita")


def _uma_vale_e_as_outras_apontam_para_ela(respostas) -> dict:
    assert sorted(r.status_code for r in respostas) == [200, 409, 409], [r.text for r in respostas]
    [certa] = [r.json() for r in respostas if r.status_code == 200]
    return certa


@pytest.mark.parametrize("ja_recebido", [False, True])
def test_o_mesmo_titulo_mandado_ao_mesmo_tempo_grava_um_so(client, auth_headers, db, contas, ja_recebido):
    banco, receita = contas
    hoje = _hoje().isoformat()
    for _ in range(5):
        corpo = {
            "id_conta_contabil": receita, "descricao": f"Corrida {uuid.uuid4().hex[:10]}", "data_vencimento": hoje, "chave_idempotencia": str(uuid.uuid4()),
            **({"valor": "30.00", "data_recebimento": hoje, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco} if ja_recebido
               else {"tipo_titulo": "A Receber", "valor_original": "30.00"}),
        }
        respostas = _juntos(*[_enviar("/api/entradas/registrar" if ja_recebido else "/api/titulos/", corpo, auth_headers)] * 3)
        certa = _uma_vale_e_as_outras_apontam_para_ela(respostas)
        assert {r.json()["detail"]["id_titulo"] for r in respostas if r.status_code == 409} == {certa["id_titulo"]}
        db.rollback()
        assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == corpo["descricao"]).count() == 1


def test_a_mesma_baixa_parcial_mandada_ao_mesmo_tempo_paga_uma_vez(client, auth_headers, db, contas):
    banco, receita = contas
    for _ in range(5):
        id_titulo = client.post("/api/titulos/", json={
            "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Corrida da baixa", "valor_original": "300.00", "data_vencimento": "2063-04-15",
        }, headers=auth_headers).json()["id_titulo"]
        corpo = {
            "id_titulo": id_titulo, "valor_pago": "100.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco,
            "chave_idempotencia": str(uuid.uuid4()),
        }
        _uma_vale_e_as_outras_apontam_para_ela(_juntos(*[_enviar("/baixar-titulo/", corpo, auth_headers)] * 3))
        db.rollback()
        assert db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == id_titulo).count() == 1
        assert db.query(TituloFinanceiro.saldo_devedor).filter(TituloFinanceiro.id_titulo == id_titulo).scalar() == 200


@pytest.mark.parametrize("a_mesma_nota", [False, True])
def test_duas_notas_ao_mesmo_tempo_no_mesmo_titulo_guardam_uma_so(client, auth_headers, db, contas, a_mesma_nota):
    _, receita = contas
    for _ in range(5):
        id_titulo = client.post("/api/titulos/", json={
            "tipo_titulo": "A Receber", "id_conta_contabil": receita, "descricao": "Corrida da nota", "valor_original": "30.00", "data_vencimento": "2063-04-15",
        }, headers=auth_headers).json()["id_titulo"]
        notas = [_anexo(client, auth_headers)] * 3 if a_mesma_nota else [_anexo(client, auth_headers) for _ in range(3)]
        respostas = _juntos(*[_enviar(f"/api/titulos/{id_titulo}/nota-fiscal", {"nota_fiscal": nota}, auth_headers) for nota in notas])
        assert sorted(r.status_code for r in respostas) == ([200, 200, 200] if a_mesma_nota else [200, 409, 409]), [r.text for r in respostas]
        [guardada] = {r.json()["nota_fiscal"] for r in respostas if r.status_code == 200}
        db.rollback()
        assert db.query(TituloFinanceiro.nota_fiscal).filter(TituloFinanceiro.id_titulo == id_titulo).scalar() == guardada
        assert db.query(AuditLog).filter(AuditLog.acao == "ANEXAR_NOTA_FISCAL", AuditLog.id_registro_afetado == id_titulo).count() == 1
