"""Correções da v9.6d (dezembro/2026), achadas na revisão antes da homologação: o formato da chave de envio, o valor em reais e centavos e a resposta da
baixa repetida.

Anos de teste: 2063 (nenhum outro teste usa)."""
import uuid
from datetime import date

import pytest

from app.models.financeiro import TituloFinanceiro
from tests.test_antifraude import _criar_conta
from tests.test_compras import _criar_fornecedor
from tests.test_registrar_saida import _anexo

pytestmark = pytest.mark.usefixtures("exercicio_financeiro_aberto")


@pytest.fixture
def cadastros(client, auth_headers):
    return {
        "receita": _criar_conta(client, auth_headers, "Receita"), "despesa": _criar_conta(client, auth_headers, "Despesa"),
        "banco": _criar_conta(client, auth_headers, "Ativo"), "fornecedor": _criar_fornecedor(client, auth_headers, f"{uuid.uuid4().int % 10**6:06d}"),
    }


def _descricao() -> str:
    return f"Correção de título {uuid.uuid4().hex[:10]}"


def _titulo(client, auth_headers, cadastros, **ajustes) -> int:
    corpo = {
        "tipo_titulo": "A Receber", "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor_original": "300.00", "data_vencimento": "2063-04-15",
        **ajustes,
    }
    r = client.post("/api/titulos/", json=corpo, headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["id_titulo"]


def _baixa(id_titulo: int, cadastros, **ajustes) -> dict:
    return {"id_titulo": id_titulo, "valor_pago": "100.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["banco"], **ajustes}


def _pedidos(client, auth_headers, cadastros) -> dict[str, tuple[str, str, dict]]:
    """Cada rota que recebe dinheiro com a chave de envio: (rota, o campo do valor, um pedido certo)."""
    hoje = date.today().isoformat()
    return {
        "título novo": ("/api/titulos/", "valor_original", {
            "tipo_titulo": "A Receber", "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor_original": "30.00", "data_vencimento": "2063-04-15",
        }),
        "entrada": ("/api/entradas/registrar", "valor", {
            "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor": "30.00", "data_vencimento": hoje, "data_recebimento": hoje,
            "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["banco"],
        }),
        "saída": ("/api/saidas/registrar", "valor", {
            "id_conta_contabil": cadastros["despesa"], "descricao": _descricao(), "valor": "30.00", "data_despesa": hoje, "data_pagamento": hoje,
            "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["banco"], "id_fornecedor": cadastros["fornecedor"],
            "nota_fiscal": _anexo(client, auth_headers), "comprovante": _anexo(client, auth_headers),
        }),
        "baixa": ("/baixar-titulo/", "valor_pago", _baixa(_titulo(client, auth_headers, cadastros), cadastros, valor_pago="30.00")),
    }


def test_a_chave_de_envio_so_aceita_letras_numeros_e_hifen_ate_o_ultimo_caractere(client, auth_headers, cadastros):
    for nome, (rota, _campo, pedido) in _pedidos(client, auth_headers, cadastros).items():
        r = client.post(rota, json={**pedido, "chave_idempotencia": f"{uuid.uuid4()}\n"}, headers=auth_headers)
        assert r.status_code == 422 and "Chave de envio" in r.text, (nome, r.text)


@pytest.mark.parametrize("valor", ["10.999", "10.005", "1000000000000.00"])
def test_o_valor_tem_no_maximo_dois_centavos_e_cabe_no_sistema(client, auth_headers, cadastros, db, valor):
    for nome, (rota, campo, pedido) in _pedidos(client, auth_headers, cadastros).items():
        r = client.post(rota, json={**pedido, campo: valor}, headers=auth_headers)
        assert r.status_code == 422 and "valor em reais" in r.text, (nome, r.text)
        if "descricao" in pedido:
            assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == pedido["descricao"]).count() == 0, nome


def test_o_valor_com_zeros_no_fim_continua_aceito(client, auth_headers, cadastros):
    for nome, (rota, campo, pedido) in _pedidos(client, auth_headers, cadastros).items():
        r = client.post(rota, json={**pedido, campo: "30.0000"}, headers=auth_headers)
        assert r.status_code == 200, (nome, r.text)


def test_a_baixa_repetida_responde_com_o_titulo_que_foi_baixado(client, auth_headers, cadastros):
    pago, outro = _titulo(client, auth_headers, cadastros), _titulo(client, auth_headers, cadastros)
    chave = str(uuid.uuid4())
    primeira = client.post("/baixar-titulo/", json=_baixa(pago, cadastros, chave_idempotencia=chave), headers=auth_headers)
    assert primeira.status_code == 200, primeira.text
    repetida = client.post("/baixar-titulo/", json=_baixa(outro, cadastros, chave_idempotencia=chave), headers=auth_headers)
    assert repetida.status_code == 409, repetida.text
    assert repetida.json()["detail"]["id_titulo"] == pago and repetida.json()["detail"]["id_lancamento"] == primeira.json()["id_lancamento"]
    assert float(client.get(f"/api/titulos/{outro}", headers=auth_headers).json()["saldo_devedor"]) == 300


def test_o_comprovante_da_entrada_tem_de_ser_um_arquivo_enviado(client, auth_headers, cadastros, db):
    hoje = date.today().isoformat()
    pedido = {
        "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor": "30.00", "data_vencimento": hoje, "data_recebimento": hoje,
        "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["banco"],
    }
    r = client.post("/api/entradas/registrar", json={**pedido, "comprovante": "/uploads/comprovantes/nao-existe.pdf"}, headers=auth_headers)
    assert r.status_code == 400 and "comprovante do recebimento" in r.text, r.text
    assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == pedido["descricao"]).count() == 0
    r = client.post("/api/entradas/registrar", json={**pedido, "comprovante": _anexo(client, auth_headers)}, headers=auth_headers)
    assert r.status_code == 200, r.text
