"""v9.6f - de quem é o poder que assina uma compra, e o que acontece quando a faixa muda com o pedido no meio.

As promessas que estes testes travam:
  1. quem pediu a compra não a aprova, nem por meio de quem recebeu a delegação dele;
  2. as duas assinaturas vêm do poder de duas pessoas DIFERENTES: quem delega e quem recebe a delegação contam como uma só;
  3. se a faixa muda e as assinaturas já bastam, o pedido não fica preso: quem pode aprovar pela faixa de agora conclui, e as regras 1 e 2 continuam;
  4. "posso aprovar" (o quadro), o número do menu e o aprovar respondem sempre a mesma coisa;
  5. o conflito de interesse vale para quem assina e para quem delegou: ninguém assina com o poder de quem tem conflito com o fornecedor;
  6. quando as assinaturas não têm como se completar porque quem pede é uma das pessoas que assinam, a tela fica sabendo: antes, pela faixa
     (`falta_quem_assine_se_eu_pedir`), e depois, pelo pedido (`falta_quem_assine`). É um aviso: a regra de aprovar não muda.

As faixas daqui: 875 a 999 (nenhum outro teste usa)."""
import uuid
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.compras import AprovacaoCompra, DelegacaoAprovacao
from app.services.compras import solicitacoes_que_aguardam_a_assinatura
from tests.apoio_mandatos import dar_posse_direto, liberar_cargo, nova_pessoa
from tests.test_compras import _criar_alcada, _criar_conta, _criar_fornecedor, _criar_solicitacao, _criar_usuario_com_mandato

ROTA = "/api/solicitacoes-compra/"


@pytest.fixture
def conta(client, auth_headers):
    return _criar_conta(client, auth_headers, f"4.1.5.{uuid.uuid4().hex[:8]}", "Despesa")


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


def _declarar_conflito(client, headers, id_associado, id_fornecedor) -> int:
    r = client.post("/api/mandatos/conflitos-interesse", json={
        "id_associado": id_associado, "id_fornecedor": id_fornecedor, "descricao": "Parente é sócio do fornecedor (teste das assinaturas).",
    }, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id_declaracao"]


@pytest.mark.parametrize("de_qual_fornecedor", ["o da compra", "qualquer um"])
def test_o_conflito_de_quem_delega_tambem_impede_a_assinatura(client, auth_headers, db, conta, de_qual_fornecedor):
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=990, valor_maximo=999)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    id_presidente, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    fornecedor, outro_fornecedor = (_criar_fornecedor(client, auth_headers, str(uuid.uuid4().int % 90000 + 10000)) for _ in range(2))
    declaracao = _declarar_conflito(client, auth_headers, id_tesoureiro, fornecedor if de_qual_fornecedor == "o da compra" else None)
    _delegar(client, tesoureiro, id_tesoureiro, id_vice)
    pedido = _criar_solicitacao(client, auth_headers, conta, valor=995, id_fornecedor=fornecedor)

    for id_pessoa, pessoa in ((id_tesoureiro, tesoureiro), (id_vice, vice)):
        assert _posso(client, db, id_pessoa, pessoa, pedido) is False
        assert _aprovar(client, pessoa, pedido).status_code == 403
    assert _aprovar(client, vice, pedido).json()["detail"] == (
        "Quem lhe delegou a aprovação declarou conflito de interesse com este fornecedor, e o conflito vale também para quem recebeu a delegação - "
        "use outro aprovador."
    )
    assert _item(client, vice, pedido)["aprovacoes"] == []
    # a compra de outro fornecedor só depende do conflito que vale para qualquer um
    de_outro = _criar_solicitacao(client, auth_headers, conta, valor=995, id_fornecedor=outro_fornecedor)
    assert _posso(client, db, id_vice, vice, de_outro) is (de_qual_fornecedor == "o da compra")
    # com a delegação também do Presidente, que não tem conflito, a assinatura usa o poder dele, mesmo sendo a do Tesoureiro a mais recente
    _delegar(client, presidente, id_presidente, id_vice)
    _delegar(client, tesoureiro, id_tesoureiro, id_vice)
    assert _posso(client, db, id_vice, vice, pedido) is True
    assert _aprovar(client, vice, pedido).json()["status"] == "Aprovada"
    db.expire_all()
    usada = db.query(DelegacaoAprovacao.id_associado_delegante).join(
        AprovacaoCompra, AprovacaoCompra.id_delegacao_usada == DelegacaoAprovacao.id_delegacao,
    ).filter(AprovacaoCompra.id_solicitacao == pedido).scalar()
    db.rollback()
    assert usada == id_presidente
    # encerrada a declaração, a delegação volta a servir
    assert client.put(f"/api/mandatos/conflitos-interesse/{declaracao}/encerrar", headers=auth_headers).status_code == 200
    assert _posso(client, db, id_vice, vice, _criar_solicitacao(client, auth_headers, conta, valor=995, id_fornecedor=fornecedor)) is True


def _faixa(client, headers, id_faixa) -> bool:
    return next(a for a in client.get("/api/alcadas-aprovacao/", headers=headers).json() if a["id_alcada"] == id_faixa)["falta_quem_assine_se_eu_pedir"]


def test_a_tela_sabe_quando_falta_quem_assine_porque_quem_pede_e_um_dos_dois(client, auth_headers, db, conta):
    dos_dois = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=880, valor_maximo=884, dupla=True)
    de_tres = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE", "VICE_TESOUREIRO"], valor_minimo=885, valor_maximo=889, dupla=True)
    de_uma = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=890, valor_maximo=894)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    _, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    _, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")

    # antes de pedir: só quem assina a faixa de dois cargos é avisado
    for pessoa, avisa in ((tesoureiro, True), (presidente, True), (vice, False), (auth_headers, False)):
        assert [_faixa(client, pessoa, f) for f in (dos_dois, de_tres, de_uma)] == [avisa, False, False]

    # no pedido aberto: o mesmo, para quem quer que olhe
    do_tesoureiro = _criar_solicitacao(client, tesoureiro, conta, valor=882)
    do_vice = _criar_solicitacao(client, vice, conta, valor=882)
    com_tres = _criar_solicitacao(client, tesoureiro, conta, valor=887)
    com_uma = _criar_solicitacao(client, tesoureiro, conta, valor=892)
    for pessoa in (presidente, tesoureiro, auth_headers):
        assert [_item(client, pessoa, p)["falta_quem_assine"] for p in (do_tesoureiro, do_vice, com_tres, com_uma)] == [True, False, False, False]
    # é só aviso: a regra continua a mesma
    assert _aprovar(client, presidente, do_tesoureiro).json()["status"] == "Aguardando Aprovação"
    assert _item(client, presidente, do_tesoureiro)["falta_quem_assine"] is True
    # quem pediu deixou o cargo e outra pessoa assumiu: agora há quem dê a segunda assinatura
    _, novo_tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    assert _item(client, presidente, do_tesoureiro)["falta_quem_assine"] is False
    assert _aprovar(client, novo_tesoureiro, do_tesoureiro).json()["status"] == "Aprovada"
    assert _item(client, presidente, do_tesoureiro)["falta_quem_assine"] is False


def test_um_cargo_de_varias_pessoas_tem_quem_assine(client, auth_headers, db, conta):
    """O Conselho Fiscal tem mais de uma pessoa no mesmo cargo: a conta é por pessoa, não por cargo."""
    faixa = _criar_alcada(client, auth_headers, ["PRESIDENTE", "CONSELHO_FISCAL"], valor_minimo=895, valor_maximo=899, dupla=True)
    _, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    liberar_cargo(client, auth_headers, "CONSELHO_FISCAL", "CONSELHO_FISCAL")
    for avisa in (True, False):  # com um conselheiro só, falta quem assine; com dois, não
        dar_posse_direto(db, nova_pessoa(db)[0].id_associado, "CONSELHO_FISCAL")
        assert _faixa(client, presidente, faixa) is avisa


def test_a_tela_sabe_quando_a_unica_assinatura_seria_a_de_quem_pede(client, auth_headers, db, conta):
    faixa = _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=875, valor_maximo=879)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    _, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    assert (_faixa(client, tesoureiro, faixa), _faixa(client, presidente, faixa)) == (True, False)
    dele, de_outro = (_criar_solicitacao(client, quem, conta, valor=877) for quem in (tesoureiro, presidente))
    assert [_item(client, presidente, p)["falta_quem_assine"] for p in (dele, de_outro)] == [True, False]
    # com a faixa mudada, a assinatura já dada por outra pessoa não basta: ainda falta alguém que possa concluir
    de_dois = _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=876, valor_maximo=879, dupla=True)
    assert _aprovar(client, presidente, dele).json()["status"] == "Aguardando Aprovação"
    assert client.put(f"/api/alcadas-aprovacao/{de_dois}/ativo?ativo=false", headers=auth_headers).status_code == 200
    assert _item(client, presidente, dele)["falta_quem_assine"] is True
    assert _aprovar(client, presidente, dele).status_code == 403
