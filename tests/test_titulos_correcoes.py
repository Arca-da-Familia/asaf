"""Correções da v9.6d (dezembro/2026), achadas na revisão antes da homologação: o formato da chave de envio, o valor em reais e centavos e a resposta da
baixa repetida.

Anos de teste: 2063 (nenhum outro teste usa)."""
import uuid
from datetime import datetime, timedelta

import pytest

from app.models.financeiro import CreditoAssociado, LancamentoContabil, TituloFinanceiro
from app.services import contabilidade
from tests.test_antifraude import _criar_conta
from tests.test_compras import _criar_fornecedor
from tests.test_documentos_institucionais import _usuario
from tests.test_registrar_saida import _anexo, _hoje
from tests.test_situacao import _criar_associado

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
    hoje = _hoje().isoformat()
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
    hoje = _hoje().isoformat()
    pedido = {
        "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor": "30.00", "data_vencimento": hoje, "data_recebimento": hoje,
        "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": cadastros["banco"],
    }
    r = client.post("/api/entradas/registrar", json={**pedido, "comprovante": "/uploads/comprovantes/nao-existe.pdf"}, headers=auth_headers)
    assert r.status_code == 400 and "comprovante do recebimento" in r.text, r.text
    assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == pedido["descricao"]).count() == 0
    r = client.post("/api/entradas/registrar", json={**pedido, "comprovante": _anexo(client, auth_headers)}, headers=auth_headers)
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ só se registra o que já aconteceu, pelo dia de Belém
@pytest.fixture
def noite_em_belem(monkeypatch):
    """O relógio parado às 23h30 de hoje em Belém: o servidor (UTC) já está no dia seguinte. Devolve o dia de Belém."""
    hoje = _hoje()

    class _Relogio(datetime):
        @classmethod
        def utcnow(cls):
            return datetime(hoje.year, hoje.month, hoje.day, 23, 30) + timedelta(hours=3)

    monkeypatch.setattr(contabilidade, "datetime", _Relogio)
    return hoje


def test_a_baixa_nao_aceita_data_no_futuro(client, auth_headers, cadastros, noite_em_belem):
    id_titulo = _titulo(client, auth_headers, cadastros)
    amanha = noite_em_belem + timedelta(days=1)
    futuras = [
        f"{amanha}T00:00:00",
        f"{noite_em_belem + timedelta(days=300)}T00:00:00",  # ano sem exercício: a recusa é a da data, não "abra o exercício"
        f"{amanha}T03:30:00Z",  # com fuso: 00h30 de amanhã em Belém
    ]
    for data in futuras:
        r = client.post("/baixar-titulo/", json=_baixa(id_titulo, cadastros, data_competencia=data), headers=auth_headers)
        assert r.status_code == 400 and "futuro" in r.json()["detail"], (data, r.text)
    pagina = client.get(f"/api/titulos/{id_titulo}", headers=auth_headers).json()
    assert pagina["baixas"] == [] and float(pagina["saldo_devedor"]) == 300

    # hoje (com hora, sem hora ou sem data) continua valendo, também às 23h30 de Belém
    for ajuste in ({"data_competencia": f"{noite_em_belem}T00:00:00"}, {"data_competencia": f"{amanha}T02:30:00Z"}, {}):
        r = client.post("/baixar-titulo/", json=_baixa(id_titulo, cadastros, **ajuste), headers=auth_headers)
        assert r.status_code == 200, (ajuste, r.text)
    baixas = client.get(f"/api/titulos/{id_titulo}", headers=auth_headers).json()["baixas"]
    assert [b["data"] for b in baixas] == [noite_em_belem.isoformat()] * 3


def test_a_entrada_e_a_saida_registradas_nao_aceitam_amanha(client, auth_headers, cadastros, noite_em_belem, db):
    amanha = (noite_em_belem + timedelta(days=1)).isoformat()
    pedidos = _pedidos(client, auth_headers, cadastros)
    for nome, campo in (("entrada", "data_recebimento"), ("saída", "data_pagamento"), ("saída", "data_despesa")):
        rota, _, corpo = pedidos[nome]
        r = client.post(rota, json={**corpo, campo: amanha}, headers=auth_headers)
        assert r.status_code == 400 and "futuro" in r.json()["detail"], (nome, campo, r.text)
        assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == corpo["descricao"]).count() == 0, (nome, campo)
    for nome in ("entrada", "saída"):
        rota, _, corpo = pedidos[nome]
        assert client.post(rota, json=corpo, headers=auth_headers).status_code == 200, nome


# ------------------------------------------------------------------ o valor escrito como dinheiro
@pytest.mark.parametrize("valor", ["1E+2", "1e2", "1_000.00", "+30", " 30.00", "30.00\n", "٣٠", "Infinity", "NaN"])
def test_o_valor_so_aceita_algarismos_e_ponto(client, auth_headers, cadastros, valor):
    for nome, (rota, campo, corpo) in _pedidos(client, auth_headers, cadastros).items():
        r = client.post(rota, json={**corpo, campo: valor}, headers=auth_headers)
        assert r.status_code == 422, (nome, r.text)
        assert "algarismos" in r.text, (nome, r.text)


def test_o_valor_em_numero_continua_aceito(client, auth_headers, cadastros):
    for nome, (rota, campo, corpo) in _pedidos(client, auth_headers, cadastros).items():
        r = client.post(rota, json={**corpo, campo: 30.5}, headers=auth_headers)
        assert r.status_code == 200, (nome, r.text)


# ------------------------------------------------------------------ três regras que não tinham teste
def test_pagamento_a_maior_so_em_titulo_de_associado(client, auth_headers, cadastros, db):
    passivo = _criar_conta(client, auth_headers, "Passivo")
    id_titulo = _titulo(client, auth_headers, cadastros, id_fornecedor=cadastros["fornecedor"])
    a_mais = _baixa(id_titulo, cadastros, valor_pago="350.00", id_conta_contabil_adiantamento=passivo)
    r = client.post("/baixar-titulo/", json=a_mais, headers=auth_headers)
    assert r.status_code == 400 and "título de um associado" in r.json()["detail"], r.text
    assert db.query(LancamentoContabil).filter(LancamentoContabil.id_titulo == id_titulo).count() == 0
    assert db.query(CreditoAssociado).filter(CreditoAssociado.id_titulo_origem == id_titulo).count() == 0

    # no título de um associado, a mesma baixa entra e a sobra vira crédito dele
    id_associado = _criar_associado(client)["id_associado"]
    do_associado = _titulo(client, auth_headers, cadastros, id_associado=id_associado)
    r = client.post("/baixar-titulo/", json={**a_mais, "id_titulo": do_associado}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["id_credito_gerado"], r.text


@pytest.mark.parametrize("campo, trecho", [("id_associado", "Associado"), ("id_fornecedor", "Fornecedor")])
def test_associado_ou_fornecedor_que_nao_existe_e_recusado(client, auth_headers, cadastros, db, campo, trecho):
    pedidos = _pedidos(client, auth_headers, cadastros)
    for nome in ("título novo", "entrada", "saída"):
        rota, _, corpo = pedidos[nome]
        corpo = {**corpo, "id_associado": None, "id_fornecedor": None, campo: 99999999}
        r = client.post(rota, json=corpo, headers=auth_headers)
        assert r.status_code == 404 and f"{trecho} não encontrado" in r.json()["detail"], (nome, r.text)
        assert db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == corpo["descricao"]).count() == 0, nome


def test_a_chave_de_envio_vale_por_pessoa(client, auth_headers, cadastros, db):
    """A chave de uma pessoa não barra (nem revela o título de) outra que mande a mesma."""
    outra_pessoa = _usuario(db, "financeiro")
    chave = str(uuid.uuid4())
    corpo = {
        "tipo_titulo": "A Receber", "id_conta_contabil": cadastros["receita"], "descricao": _descricao(), "valor_original": "30.00", "data_vencimento": "2063-04-15",
        "chave_idempotencia": chave,
    }
    primeiro = client.post("/api/titulos/", json=corpo, headers=auth_headers)
    da_outra = client.post("/api/titulos/", json={**corpo, "descricao": _descricao()}, headers=outra_pessoa)
    assert primeiro.status_code == da_outra.status_code == 200, (primeiro.text, da_outra.text)
    assert primeiro.json()["id_titulo"] != da_outra.json()["id_titulo"]
    # e cada uma, repetindo o próprio envio, é barrada com o próprio título
    for cabecalho, resposta in ((auth_headers, primeiro), (outra_pessoa, da_outra)):
        repetido = client.post("/api/titulos/", json=corpo, headers=cabecalho)
        assert repetido.status_code == 409 and repetido.json()["detail"]["id_titulo"] == resposta.json()["id_titulo"], repetido.text
