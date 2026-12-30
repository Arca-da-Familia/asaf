"""v9.6f - de quem é o poder que assina uma compra, e o que acontece quando a faixa muda com o pedido no meio.

As promessas que estes testes travam:
  1. quem pediu a compra não a aprova, nem por meio de quem recebeu a delegação dele;
  2. as duas assinaturas vêm do poder de duas pessoas DIFERENTES: quem delega e quem recebe a delegação contam como uma só;
  3. se a faixa muda e as assinaturas já bastam, o pedido não fica preso: quem pode aprovar pela faixa de agora conclui, e as regras 1 e 2 continuam;
  4. "posso aprovar" (o quadro), o número do menu e o aprovar respondem sempre a mesma coisa.

As faixas daqui: 900 a 989 (nenhum outro teste usa)."""
import uuid
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.compras import AprovacaoCompra
from app.services.compras import solicitacoes_que_aguardam_a_assinatura
from tests.test_compras import _criar_alcada, _criar_conta, _criar_solicitacao, _criar_usuario_com_mandato

ROTA = "/api/solicitacoes-compra/"


@pytest.fixture
def conta(client, auth_headers):
    return _criar_conta(client, auth_headers, f"4.1.5{uuid.uuid4().int % 10000:04d}", "Despesa")


def _delegar(client, headers, de, para):
    r = client.post("/api/delegacoes-aprovacao/", json={
        "id_associado_delegante": de, "id_associado_delegado": para, "data_fim": (datetime.utcnow() + timedelta(days=10)).isoformat(),
        "motivo": "Férias (teste das assinaturas)",
    }, headers=headers)
    assert r.status_code == 200, r.text


def _aprovar(client, headers, pedido):
    return client.post(f"{ROTA}{pedido}/aprovar", headers=headers)


def _editar(client, headers, id_faixa, minimo, maximo, cargos, dupla):
    r = client.put(f"/api/alcadas-aprovacao/{id_faixa}", json={
        "valor_minimo": minimo, "valor_maximo": maximo, "cargos_autorizados": cargos, "exige_dupla_assinatura": dupla,
    }, headers=headers)
    assert r.status_code == 200, r.text


def _item(client, headers, pedido):
    return next(i for i in client.get(ROTA, headers=headers).json() if i["id_solicitacao"] == pedido)


def _posso(client, db, id_associado, headers, pedido) -> bool:
    """O "posso aprovar" do quadro, que tem de ser o mesmo do número do menu."""
    posso = _item(client, headers, pedido)["posso_aprovar"]
    id_usuario = db.query(Associado.id_usuario).filter(Associado.id_associado == id_associado).scalar()
    no_menu = pedido in [p["solicitacao"].id_solicitacao for p in solicitacoes_que_aguardam_a_assinatura(db, id_usuario)]
    db.rollback()
    assert posso is no_menu
    return posso


def test_quem_pediu_nao_aprova_nem_pela_delegacao_que_deu(client, auth_headers, db, conta):
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=900, valor_maximo=909)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_presidente, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    pedido = _criar_solicitacao(client, tesoureiro, conta, valor=905)
    de_outro = _criar_solicitacao(client, auth_headers, conta, valor=905)
    _delegar(client, tesoureiro, id_tesoureiro, id_vice)

    assert _posso(client, db, id_vice, vice, pedido) is False
    r = _aprovar(client, vice, pedido)
    assert r.status_code == 403
    assert r.json()["detail"] == "Quem lhe delegou a aprovação foi quem pediu esta compra, e quem pede não aprova, nem por delegação."
    assert _item(client, vice, pedido)["aprovacoes"] == []
    # a mesma delegação serve para a compra que outra pessoa pediu
    assert _posso(client, db, id_vice, vice, de_outro) is True
    assert _aprovar(client, vice, de_outro).json()["status"] == "Aprovada"
    # e quem recebeu também a delegação do Presidente aprova com o poder dele
    _delegar(client, presidente, id_presidente, id_vice)
    assert _posso(client, db, id_vice, vice, pedido) is True
    assert _aprovar(client, vice, pedido).json()["status"] == "Aprovada"


@pytest.mark.parametrize("quem_assina_antes", ["quem delegou", "quem recebeu"])
def test_quem_delega_e_quem_recebe_contam_como_uma_assinatura(client, auth_headers, db, conta, quem_assina_antes):
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=910, valor_maximo=919, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    id_presidente, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=915)
    _delegar(client, tesoureiro, id_tesoureiro, id_vice)
    primeiro, (id_segundo, segundo) = (tesoureiro, (id_vice, vice)) if quem_assina_antes == "quem delegou" else (vice, (id_tesoureiro, tesoureiro))

    assert _aprovar(client, primeiro, pedido).json()["status"] == "Aguardando Aprovação"
    assert _posso(client, db, id_segundo, segundo, pedido) is False
    r = _aprovar(client, segundo, pedido)
    assert r.status_code == 403
    assert r.json()["detail"] == (
        "As duas assinaturas precisam vir de pessoas diferentes: quem delega a aprovação e quem a recebe contam como uma só, e esta compra já tem essa."
    )
    item = _item(client, auth_headers, pedido)
    assert item["etapa"] == "esperando" and len(item["aprovacoes"]) == 1
    # a segunda assinatura é a do Presidente
    assert _posso(client, db, id_presidente, presidente, pedido) is True
    assert _aprovar(client, presidente, pedido).json()["status"] == "Aprovada"


def test_quem_recebeu_duas_delegacoes_usa_a_mais_recente_e_uma_so(client, auth_headers, db, conta):
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=970, valor_maximo=979, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    id_presidente, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=975)
    _delegar(client, tesoureiro, id_tesoureiro, id_vice)
    _delegar(client, presidente, id_presidente, id_vice)
    assert _aprovar(client, vice, pedido).json()["status"] == "Aguardando Aprovação"
    # quem recebeu os dois poderes é uma pessoa só: não assina duas vezes
    assert _aprovar(client, vice, pedido).status_code == 400
    assert _posso(client, db, id_presidente, presidente, pedido) is False
    assert _posso(client, db, id_tesoureiro, tesoureiro, pedido) is True
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aprovada"


def test_quem_ja_assinou_conclui_quando_a_faixa_passa_a_pedir_uma_assinatura_so(client, auth_headers, db, conta):
    cargos = ["TESOUREIRO", "PRESIDENTE"]
    id_faixa = _criar_alcada(client, auth_headers, cargos, valor_minimo=920, valor_maximo=929, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=925)
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aguardando Aprovação"
    assert _posso(client, db, id_tesoureiro, tesoureiro, pedido) is False
    assert _aprovar(client, tesoureiro, pedido).status_code == 400

    _editar(client, auth_headers, id_faixa, 920, 929, cargos, False)
    # mudar a faixa não aprova nada sozinho: alguém que pode aprovar conclui
    item = _item(client, tesoureiro, pedido)
    assert (item["etapa"], item["exigidas"], len(item["aprovacoes"])) == ("esperando", 1, 1)
    assert _posso(client, db, id_tesoureiro, tesoureiro, pedido) is True
    r = _aprovar(client, tesoureiro, pedido)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Aprovada" and r.json()["id_titulo_gerado"]
    # a pessoa concluiu, não assinou de novo
    assert db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao == pedido).count() == 1
    db.rollback()


def test_a_faixa_inativada_tambem_deixa_concluir_pela_faixa_que_passa_a_valer(client, auth_headers, db, conta):
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=930, valor_maximo=939)
    de_cima = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=931, valor_maximo=939, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=935)
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aguardando Aprovação"
    assert client.put(f"/api/alcadas-aprovacao/{de_cima}/ativo?ativo=false", headers=auth_headers).status_code == 200
    assert _posso(client, db, id_tesoureiro, tesoureiro, pedido) is True
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aprovada"


def test_com_a_faixa_mudada_so_conclui_quem_pode_aprovar_pela_faixa_de_agora(client, auth_headers, db, conta):
    id_faixa = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=940, valor_maximo=949, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    id_presidente, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    pedido = _criar_solicitacao(client, presidente, conta, valor=945)
    _delegar(client, presidente, id_presidente, id_vice)
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aguardando Aprovação"
    _editar(client, auth_headers, id_faixa, 940, 949, ["PRESIDENTE"], False)
    # o Tesoureiro saiu da faixa; o Presidente pediu a compra; e o delegado do Presidente usa o poder de quem pediu: nenhum conclui
    for id_pessoa, pessoa in ((id_tesoureiro, tesoureiro), (id_presidente, presidente), (id_vice, vice)):
        assert _posso(client, db, id_pessoa, pessoa, pedido) is False
        assert _aprovar(client, pessoa, pedido).status_code == 403
    # a faixa volta a incluir o Tesoureiro: agora ele conclui
    _editar(client, auth_headers, id_faixa, 940, 949, ["TESOUREIRO"], False)
    assert _posso(client, db, id_tesoureiro, tesoureiro, pedido) is True
    assert _aprovar(client, tesoureiro, pedido).json()["status"] == "Aprovada"


def test_quem_ainda_nao_assinou_conclui_e_a_assinatura_dele_fica_registrada(client, auth_headers, db, conta):
    cargos = ["TESOUREIRO", "PRESIDENTE"]
    id_faixa = _criar_alcada(client, auth_headers, cargos, valor_minimo=950, valor_maximo=959, dupla=True)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    _, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=955)
    _aprovar(client, tesoureiro, pedido)
    _editar(client, auth_headers, id_faixa, 950, 959, ["PRESIDENTE"], False)
    assert _aprovar(client, presidente, pedido).json()["status"] == "Aprovada"
    assert len(_item(client, auth_headers, pedido)["aprovacoes"]) == 2


@pytest.mark.parametrize("valor", [1_000_000_000_000, "99999999999999999", "999999999999.999", "1E+30"])
def test_valor_maior_do_que_o_sistema_guarda_e_recusado_com_explicacao(client, auth_headers, conta, valor):
    faixa = {"valor_minimo": 1, "valor_maximo": 2, "cargos_autorizados": ["TESOUREIRO"], "exige_dupla_assinatura": False}
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=969)
    for metodo, rota, corpo in (
        ("post", "/api/alcadas-aprovacao/", {**faixa, "valor_maximo": valor}),
        ("post", "/api/alcadas-aprovacao/", {**faixa, "valor_minimo": valor, "valor_maximo": None}),
        ("put", "/api/alcadas-aprovacao/999999999", {**faixa, "valor_maximo": valor}),
        ("post", ROTA, {"descricao": "Valor enorme (teste)", "valor_estimado": valor, "id_conta_contabil": conta}),
        ("post", f"{ROTA}{pedido}/cotacoes", {"id_fornecedor": 1, "valor": valor}),
    ):
        r = getattr(client, metodo)(rota, json=corpo, headers=auth_headers)
        assert r.status_code == 422, (rota, r.status_code, r.text)
        assert "R$ 999.999.999.999,99" in r.text
