"""v9.6f - "Editar" na régua de Alçadas (desenho `fin-alcadas`, opção 1): muda os valores, os cargos e a dupla assinatura de uma faixa, com as mesmas
regras do cadastro, e o antes e o depois ficam na Auditoria."""
from datetime import datetime, timedelta
from decimal import Decimal

from app.models.compras import DelegacaoAprovacao
from app.models.core import AuditLog
from app.services.calendario import dia_local, fuso_da_associacao, instante_local
from tests.test_compras import _criar_alcada, _criar_usuario_com_mandato
from tests.test_documentos_institucionais import _usuario

ROTA = "/api/alcadas-aprovacao/"
NOVA = {"valor_minimo": 6110.5, "valor_maximo": 6120, "cargos_autorizados": ["PRESIDENTE", "TESOUREIRO"], "exige_dupla_assinatura": True}


def _faixa(client, headers, id_alcada):
    return next(a for a in client.get(ROTA, headers=headers).json() if a["id_alcada"] == id_alcada)


def test_editar_muda_a_faixa_e_guarda_o_antes_e_o_depois(client, auth_headers, db):
    id_alcada = _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=6101, valor_maximo=6109)
    r = client.put(f"{ROTA}{id_alcada}", json=NOVA, headers=auth_headers)
    assert r.status_code == 200, r.text
    faixa = _faixa(client, auth_headers, id_alcada)
    assert (Decimal(str(faixa["valor_minimo"])), Decimal(str(faixa["valor_maximo"]))) == (Decimal("6110.5"), Decimal("6120"))
    assert faixa["cargos_autorizados"] == ["PRESIDENTE", "TESOUREIRO"]
    assert faixa["exige_dupla_assinatura"] is True and faixa["ativo"] is True
    registro = (
        db.query(AuditLog).filter(AuditLog.tabela_afetada == "alcadas_aprovacao", AuditLog.id_registro_afetado == id_alcada, AuditLog.acao == "UPDATE").one()
    )
    antes, depois = str(registro.dados_antes), str(registro.dados_depois)
    assert "6101" in antes and "6120" in depois and "PRESIDENTE" not in antes and "PRESIDENTE" in depois


def test_editar_recusa_o_mesmo_que_o_cadastro_e_nada_muda(client, auth_headers):
    id_alcada = _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=6201, valor_maximo=6209)
    antes = _faixa(client, auth_headers, id_alcada)
    for errado in ({"valor_maximo": 1}, {"cargos_autorizados": []}, {"cargos_autorizados": ["NAO_EXISTE"]}, {"valor_minimo": -1}, {"valor_minimo": "abc"}):
        r = client.put(f"{ROTA}{id_alcada}", json={**NOVA, **errado}, headers=auth_headers)
        assert r.status_code in (400, 422), (errado, r.text)
    assert _faixa(client, auth_headers, id_alcada) == antes
    assert client.put(f"{ROTA}999999999", json=NOVA, headers=auth_headers).status_code == 404


def test_quem_so_audita_nao_edita_nem_descobre_se_a_faixa_existe(client, auth_headers, db):
    id_alcada = _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=6301, valor_maximo=6309)
    auditor = _usuario(db, "financeiro_auditar")
    assert client.put(f"{ROTA}{id_alcada}", json=NOVA).status_code == 401
    for alvo in (id_alcada, 999_999_999):
        r = client.put(f"{ROTA}{alvo}", json=NOVA, headers=auditor)
        assert r.status_code == 403 and r.json()["detail"] == "Sem permissão 'financeiro'."


def test_a_delegacao_vale_ate_o_fim_do_ultimo_dia_em_belem(client, auth_headers, db):
    """A tela pede um DIA ("até 20/12/2026"): vale até o fim dele no relógio da associação, não até a meia-noite em que ele começa."""
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, _ = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    hoje = datetime.now(fuso_da_associacao(db)).date()
    r = client.post("/api/delegacoes-aprovacao/", json={
        "id_associado_delegante": id_tesoureiro, "id_associado_delegado": id_vice, "data_fim": hoje.isoformat(), "motivo": "Só hoje (teste)",
    }, headers=tesoureiro)
    assert r.status_code == 200, r.text
    gravada = db.get(DelegacaoAprovacao, r.json()["id_delegacao"])
    assert dia_local(gravada.data_fim, fuso_da_associacao(db)) == hoje
    na_lista = next(d for d in client.get("/api/delegacoes-aprovacao/", headers=tesoureiro).json() if d["id_delegacao"] == gravada.id_delegacao)
    assert (na_lista["cargo_delegante"], na_lista["cargo_delegado"]) == ("1º Tesoureiro", "2º Tesoureiro")
    assert instante_local(gravada.data_fim, fuso_da_associacao(db)).strftime("%H:%M") == "23:59"


def test_a_delegacao_marcada_para_um_dia_comeca_quando_ele_comeca_em_belem(client, auth_headers, db):
    """O dia do começo segue a mesma regra do fim: 00:00 no relógio da associação, e não no do servidor."""
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, _ = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    fuso = fuso_da_associacao(db)
    amanha = datetime.now(fuso).date() + timedelta(days=1)

    def delegar(inicio, fim):
        return client.post("/api/delegacoes-aprovacao/", json={
            "id_associado_delegante": id_tesoureiro, "id_associado_delegado": id_vice, "data_inicio": inicio, "data_fim": fim, "motivo": "Só amanhã (teste)",
        }, headers=tesoureiro)

    r = delegar(amanha.isoformat(), amanha.isoformat())
    assert r.status_code == 200, r.text
    gravada = db.get(DelegacaoAprovacao, r.json()["id_delegacao"])
    assert instante_local(gravada.data_inicio, fuso).strftime("%d/%m/%Y %H:%M") == amanha.strftime("%d/%m/%Y 00:00")
    assert dia_local(gravada.data_fim, fuso) == amanha
    # o fim antes do começo continua recusado
    assert delegar(amanha.isoformat(), (amanha - timedelta(days=1)).isoformat()).status_code == 400
