"""v9.6f - `GET /api/solicitacoes-compra/` ampliada para o quadro de Compras do mês (desenho `fin-compras-2`, opção 1, e o celular `fin-compras`,
opção 2, escolhidos pelo Presidente).

As promessas que estes testes travam:
  1. a mudança é ADITIVA: quem chama sem os parâmetros novos recebe a lista de sempre (as 12 chaves de antes), mais os campos novos;
  2. com `mes` (AAAA-MM, o mês de BELÉM), vêm só os pedidos do mês e, à parte, `de_outros_meses`: os de meses anteriores que ainda esperam
     assinatura (a faixa amarela da tela), com os mesmos filtros;
  3. os filtros: quem pediu, a faixa de valor, a busca e "Só a minha assinatura";
  4. cada pedido diz `exigidas` (1 ou 2 pela alçada), quem já assinou e `posso_aprovar`, calculado no SERVIDOR pela mesma regra de aprovar:
     quem pediu não aprova (segregação), quem já assinou não assina de novo, a delegação só vale dentro do período e "Só a minha assinatura"
     devolve exatamente o que o número do menu conta;
  5. a etapa "Paga" vem do título gerado (o pedido nunca grava "Paga");
  6. quem só audita (`financeiro_auditar`, o Conselho Fiscal) não lista nem aprova.

O banco dos testes é um só para a suíte inteira: os pedidos daqui moram em 2072 (a data é mudada direto no banco) e cada teste filtra pela
própria marca na busca. As faixas de alçada daqui (711 a 769 e 1751 a 1759); os anos são 2072 e 2073 não cruzam as de nenhum outro teste."""
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.models.associados import Associado
from app.models.compras import DelegacaoAprovacao, SolicitacaoCompra
from app.routers import financeiro as financeiro_router
from app.services import compras as compras_service
from tests.apoio_mandatos import liberar_cargo
from tests.test_compras import _criar_alcada, _criar_conta, _criar_fornecedor, _criar_solicitacao, _criar_usuario_com_mandato
from tests.test_documentos_institucionais import _usuario

ROTA = "/api/solicitacoes-compra/"
CHAVES_DE_ANTES = {
    "id_solicitacao", "descricao", "justificativa", "id_fornecedor", "valor_estimado", "id_conta_contabil", "id_centro_custo", "status",
    "id_usuario_solicitante", "motivo_reprovacao", "id_titulo_gerado", "data_solicitacao",
}
CHAVES_NOVAS = {
    "nome_solicitante", "cargo_solicitante", "fornecedor", "etapa", "aprovacoes", "exigidas", "alcada", "posso_aprovar", "faltam_cotacoes", "cotacoes", "titulo", "falta_quem_assine",
}


def _marca() -> str:
    return f"q96f{uuid.uuid4().hex[:8]}"


def _pedido(client, headers, conta, marca, valor, id_fornecedor=None, descricao="") -> int:
    r = client.post(ROTA, json={
        "descricao": f"{descricao or 'Pedido'} {marca}", "valor_estimado": valor, "id_conta_contabil": conta, "id_fornecedor": id_fornecedor,
    }, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id_solicitacao"]


def _mudar_data(db, id_solicitacao: int, quando: datetime) -> None:
    db.query(SolicitacaoCompra).filter(SolicitacaoCompra.id_solicitacao == id_solicitacao).update({"data_solicitacao": quando})
    db.commit()


def _quadro(client, headers, **parametros) -> dict:
    r = client.get(ROTA, params=parametros, headers=headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert isinstance(corpo, dict), "com o mês, a resposta é um objeto (itens e de_outros_meses)"
    return corpo


def _lista(client, headers, **parametros) -> list:
    r = client.get(ROTA, params=parametros, headers=headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert isinstance(corpo, list), "sem o mês, a resposta continua sendo a lista de sempre"
    return corpo


def _ids(itens) -> list[int]:
    return [i["id_solicitacao"] for i in itens]


def _id_usuario(db, id_associado: int) -> int:
    id_usuario = db.query(Associado.id_usuario).filter(Associado.id_associado == id_associado).scalar()
    db.rollback()
    return id_usuario


def _nome(db, id_associado: int) -> str:
    nome = db.query(Associado).filter(Associado.id_associado == id_associado).one().nome_completo
    db.rollback()
    return nome


def test_sem_os_parametros_novos_vem_a_lista_de_sempre_com_os_campos_novos(client, auth_headers):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    id_pedido = _pedido(client, auth_headers, conta, marca, 716)

    lista = _lista(client, auth_headers)
    assert lista, "a lista tem ao menos o pedido criado agora"
    for item in lista:
        assert CHAVES_DE_ANTES <= set(item), "nenhuma chave de antes some"
        assert CHAVES_NOVAS <= set(item)
    assert id_pedido in _ids(lista)
    # o filtro antigo continua igual
    aguardando = _lista(client, auth_headers, status="Aguardando Aprovação")
    assert id_pedido in _ids(aguardando)
    assert all(i["status"] == "Aguardando Aprovação" for i in aguardando)
    # a mais nova primeiro, como antes
    datas = [(i["data_solicitacao"], i["id_solicitacao"]) for i in lista]
    assert datas == sorted(datas, reverse=True)


def test_o_mes_e_o_de_belem_e_os_de_meses_anteriores_que_ainda_esperam_vem_a_parte(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    em_marco = _pedido(client, auth_headers, conta, marca, 717)
    fim_de_marco = _pedido(client, auth_headers, conta, marca, 717)
    de_fevereiro = _pedido(client, auth_headers, conta, marca, 717)
    reprovado_em_fevereiro = _pedido(client, auth_headers, conta, marca, 717)
    de_abril = _pedido(client, auth_headers, conta, marca, 717)
    r = client.post(f"{ROTA}{reprovado_em_fevereiro}/reprovar", json={"motivo": "Teste do quadro"}, headers=auth_headers)
    assert r.status_code == 200, r.text

    _mudar_data(db, em_marco, datetime(2072, 3, 10, 12, 0))
    # 01/04 às 01h30 no relógio do servidor (UTC) é 31/03 às 22h30 em Belém: o pedido é de MARÇO
    _mudar_data(db, fim_de_marco, datetime(2072, 4, 1, 1, 30))
    _mudar_data(db, de_fevereiro, datetime(2072, 2, 15, 12, 0))
    _mudar_data(db, reprovado_em_fevereiro, datetime(2072, 2, 20, 12, 0))
    _mudar_data(db, de_abril, datetime(2072, 4, 15, 12, 0))

    marco = _quadro(client, auth_headers, mes="2072-03", busca=marca)
    assert marco["mes"] == "2072-03"
    assert _ids(marco["itens"]) == [fim_de_marco, em_marco], "só março, a mais nova primeiro"
    # o de fevereiro que ainda espera vai para a faixa amarela; o reprovado não espera ninguém; o de abril não é de mês anterior
    assert _ids(marco["de_outros_meses"]) == [de_fevereiro]

    abril = _quadro(client, auth_headers, mes="2072-04", busca=marca)
    assert _ids(abril["itens"]) == [de_abril]
    # os mais antigos primeiro: o que espera há mais tempo vem antes
    assert _ids(abril["de_outros_meses"]) == [de_fevereiro, em_marco, fim_de_marco]

    fevereiro = _quadro(client, auth_headers, mes="2072-02", busca=marca)
    assert _ids(fevereiro["itens"]) == [reprovado_em_fevereiro, de_fevereiro]
    assert fevereiro["de_outros_meses"] == []
    reprovado = next(i for i in fevereiro["itens"] if i["id_solicitacao"] == reprovado_em_fevereiro)
    assert reprovado["etapa"] == "reprovada"
    assert reprovado["motivo_reprovacao"] == "Teste do quadro"


def test_os_filtros_quem_pediu_faixa_de_valor_e_busca(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    fornecedor = _criar_fornecedor(client, auth_headers, f"96{uuid.uuid4().int % 100:02d}")
    marca = _marca()
    id_associado, headers_quem_pede = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    do_admin = _pedido(client, auth_headers, conta, marca, 722, descricao="Lona para o bazar")
    do_vice = _pedido(client, headers_quem_pede, conta, marca, 735, id_fornecedor=fornecedor, descricao="Cadeiras")
    for id_pedido in (do_admin, do_vice):
        _mudar_data(db, id_pedido, datetime(2072, 5, 10, 12, 0))

    tudo = _quadro(client, auth_headers, mes="2072-05", busca=marca)
    assert sorted(_ids(tudo["itens"])) == sorted([do_admin, do_vice])
    item_do_vice = next(i for i in tudo["itens"] if i["id_solicitacao"] == do_vice)
    assert item_do_vice["nome_solicitante"] == _nome(db, id_associado)
    assert item_do_vice["fornecedor"] == "Fornecedor Teste Compras"

    so_do_vice = _quadro(client, auth_headers, mes="2072-05", busca=marca, id_usuario_solicitante=_id_usuario(db, id_associado))
    assert _ids(so_do_vice["itens"]) == [do_vice]

    na_faixa = _quadro(client, auth_headers, mes="2072-05", busca=marca, valor_min="730", valor_max="739")
    assert _ids(na_faixa["itens"]) == [do_vice]
    sem_teto = _quadro(client, auth_headers, mes="2072-05", busca=marca, valor_min="723")
    assert _ids(sem_teto["itens"]) == [do_vice]

    # a busca acha pela descrição, pelo nome de quem pediu e pelo fornecedor (sem diferença de maiúsculas)
    assert _ids(_quadro(client, auth_headers, mes="2072-05", busca=f"LONA PARA O BAZAR {marca}")["itens"]) == [do_admin]
    por_nome = _quadro(client, auth_headers, mes="2072-05", busca=_nome(db, id_associado))["itens"]
    assert do_vice in _ids(por_nome) and do_admin not in _ids(por_nome)
    assert do_vice in _ids(_quadro(client, auth_headers, mes="2072-05", busca="fornecedor teste compras")["itens"])


def test_exigidas_quem_ja_assinou_e_posso_aprovar_vem_do_servidor(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    # faixa só deste teste, com dupla assinatura (1º Tesoureiro e Presidente)
    _criar_alcada(client, auth_headers, ["TESOUREIRO", "PRESIDENTE"], valor_minimo=711, valor_maximo=714, dupla=True)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    _, presidente = _criar_usuario_com_mandato(client, auth_headers, "PRESIDENTE")
    _, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")

    pedido = _pedido(client, auth_headers, conta, marca, 712)
    pedido_do_tesoureiro = _pedido(client, tesoureiro, conta, marca, 713)
    for id_pedido in (pedido, pedido_do_tesoureiro):
        _mudar_data(db, id_pedido, datetime(2072, 6, 10, 12, 0))

    def item(headers, id_pedido):
        itens = _quadro(client, headers, mes="2072-06", busca=marca)["itens"]
        return next(i for i in itens if i["id_solicitacao"] == id_pedido)

    antes = item(tesoureiro, pedido)
    assert antes["etapa"] == "esperando"
    assert antes["exigidas"] == 2
    assert antes["aprovacoes"] == []
    assert antes["posso_aprovar"] is True
    assert antes["alcada"]["cargos"] == ["Presidente", "1º Tesoureiro"]
    assert antes["alcada"]["exige_dupla_assinatura"] is True
    assert Decimal(str(antes["alcada"]["valor_minimo"])) == Decimal("711")
    # o 2º Tesoureiro não tem o cargo da faixa
    assert item(vice, pedido)["posso_aprovar"] is False
    # quem pediu não aprova o próprio pedido (segregação), mas o outro cargo pode
    assert item(tesoureiro, pedido_do_tesoureiro)["posso_aprovar"] is False
    assert item(presidente, pedido_do_tesoureiro)["posso_aprovar"] is True

    r = client.post(f"{ROTA}{pedido}/aprovar", headers=tesoureiro)
    assert r.status_code == 200, r.text
    depois = item(tesoureiro, pedido)
    # já assinou: não assina de novo; a assinatura dele aparece com o nome e a data
    assert depois["posso_aprovar"] is False
    assert [a["nome"] for a in depois["aprovacoes"]] == [_nome(db, id_tesoureiro)]
    assert depois["aprovacoes"][0]["data"] and depois["aprovacoes"][0]["por_delegacao"] is False
    de_hoje = _pedido(client, tesoureiro, conta, marca, 714)

    def cargo_de_quem_pediu(id_pedido):
        return next(i for i in _lista(client, presidente, busca=marca) if i["id_solicitacao"] == id_pedido)["cargo_solicitante"]

    # nome E cargo, de quem assinou e de quem pediu; quem não tem mandato aparece só com o nome
    assert depois["aprovacoes"][0]["cargo"] == "1º Tesoureiro" and depois["cargo_solicitante"] is None
    assert cargo_de_quem_pediu(de_hoje) == "1º Tesoureiro"
    # o cargo é o do dia da assinatura: o mandato que termina depois não o apaga
    liberar_cargo(client, auth_headers, "DIRETORIA_EXECUTIVA", "TESOUREIRO")
    encerrado = item(presidente, pedido)
    assert encerrado["aprovacoes"][0]["cargo"] == "1º Tesoureiro"
    assert cargo_de_quem_pediu(de_hoje) == "1º Tesoureiro"
    assert item(presidente, pedido)["posso_aprovar"] is True

    r = client.post(f"{ROTA}{pedido}/aprovar", headers=presidente)
    assert r.status_code == 200, r.text
    aprovado = item(presidente, pedido)
    assert aprovado["etapa"] == "aprovada"
    assert aprovado["status"] == "Aprovada"
    assert aprovado["exigidas"] == 2 and len(aprovado["aprovacoes"]) == 2
    assert aprovado["posso_aprovar"] is False
    assert aprovado["titulo"]["id_titulo"] == r.json()["id_titulo_gerado"]
    assert aprovado["titulo"]["situacao"] == "Pendente"
    assert aprovado["titulo"]["vencimento"] and aprovado["titulo"]["pago_em"] is None


def test_so_a_minha_assinatura_e_exatamente_o_que_o_numero_do_menu_conta(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=741, valor_maximo=744)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    espera_por_ele = _pedido(client, auth_headers, conta, marca, 742)
    pedido_dele = _pedido(client, tesoureiro, conta, marca, 743)
    _mudar_data(db, espera_por_ele, datetime(2072, 7, 10, 12, 0))
    _mudar_data(db, pedido_dele, datetime(2072, 7, 11, 12, 0))

    so_minha = _lista(client, tesoureiro, so_minha_assinatura="true")
    assert all(i["posso_aprovar"] for i in so_minha)
    ids_da_lista = set(_ids(so_minha))
    assert espera_por_ele in ids_da_lista and pedido_dele not in ids_da_lista

    id_usuario = _id_usuario(db, id_tesoureiro)
    do_menu = {p["solicitacao"].id_solicitacao for p in compras_service.solicitacoes_que_aguardam_a_assinatura(db, id_usuario)}
    db.rollback()
    assert ids_da_lista == do_menu
    pendencias = client.get("/api/financeiro/pendencias", headers=tesoureiro).json()
    assert pendencias["contadores"]["compras"] == len(ids_da_lista)

    # com o mês, o filtro vale nos dois blocos
    julho = _quadro(client, tesoureiro, mes="2072-07", busca=marca, so_minha_assinatura="true")
    assert _ids(julho["itens"]) == [espera_por_ele]
    agosto = _quadro(client, tesoureiro, mes="2072-08", busca=marca, so_minha_assinatura="true")
    assert _ids(agosto["de_outros_meses"]) == [espera_por_ele]
    # "Só a minha assinatura" é só um filtro: sem ele, o pedido que o tesoureiro fez continua na lista dele
    assert pedido_dele in _ids(_quadro(client, tesoureiro, mes="2072-07", busca=marca)["itens"])


def test_so_a_minha_assinatura_nem_le_o_que_ja_foi_decidido_ou_que_a_pessoa_pediu(client, auth_headers, db, monkeypatch):
    """O celular abre nesta lista: ela não pode ficar mais pesada a cada compra decidida."""
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=761, valor_maximo=764)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    espera = _pedido(client, auth_headers, conta, marca, 762)
    decidido = _pedido(client, auth_headers, conta, marca, 762)
    _pedido(client, tesoureiro, conta, marca, 762)
    assert client.post(f"{ROTA}{decidido}/aprovar", headers=tesoureiro).status_code == 200
    lidos, montar = [], compras_service._montar_pedidos
    monkeypatch.setattr(compras_service, "_montar_pedidos", lambda db, pedidos, *a: lidos.extend(p.id_solicitacao for p in pedidos) or montar(db, pedidos, *a))
    assert _ids(_lista(client, tesoureiro, so_minha_assinatura="true", busca=marca)) == [espera]
    assert lidos == [espera]


def test_a_delegacao_so_vale_dentro_do_periodo(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=721, valor_maximo=724)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    pedido = _pedido(client, auth_headers, conta, marca, 722)
    _mudar_data(db, pedido, datetime(2072, 9, 10, 12, 0))

    def posso(headers) -> bool:
        itens = _quadro(client, headers, mes="2072-09", busca=marca)["itens"]
        return next(i for i in itens if i["id_solicitacao"] == pedido)["posso_aprovar"]

    assert posso(vice) is False
    r = client.post("/api/delegacoes-aprovacao/", json={
        "id_associado_delegante": id_tesoureiro, "id_associado_delegado": id_vice,
        "data_fim": (datetime.utcnow() + timedelta(days=10)).isoformat(), "motivo": "Férias do tesoureiro (teste do quadro)",
    }, headers=tesoureiro)
    assert r.status_code == 200, r.text
    id_delegacao = r.json()["id_delegacao"]
    assert posso(vice) is True

    # terminada a delegação, o 2º Tesoureiro volta a não poder
    db.query(DelegacaoAprovacao).filter(DelegacaoAprovacao.id_delegacao == id_delegacao).update(
        {"data_fim": datetime.utcnow() - timedelta(days=1), "data_inicio": datetime.utcnow() - timedelta(days=5)},
    )
    db.commit()
    assert posso(vice) is False
    # e a que ainda não começou também não vale
    db.query(DelegacaoAprovacao).filter(DelegacaoAprovacao.id_delegacao == id_delegacao).update(
        {"data_inicio": datetime.utcnow() + timedelta(days=2), "data_fim": datetime.utcnow() + timedelta(days=5)},
    )
    db.commit()
    assert posso(vice) is False


def test_a_assinatura_por_delegacao_aparece_marcada(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=751, valor_maximo=754)
    id_tesoureiro, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_vice, vice = _criar_usuario_com_mandato(client, auth_headers, "VICE_TESOUREIRO")
    r = client.post("/api/delegacoes-aprovacao/", json={
        "id_associado_delegante": id_tesoureiro, "id_associado_delegado": id_vice,
        "data_fim": (datetime.utcnow() + timedelta(days=10)).isoformat(), "motivo": "Viagem (teste do quadro)",
    }, headers=tesoureiro)
    assert r.status_code == 200, r.text
    pedido = _pedido(client, auth_headers, conta, marca, 752)
    r = client.post(f"{ROTA}{pedido}/aprovar", headers=vice)
    assert r.status_code == 200, r.text
    _mudar_data(db, pedido, datetime(2072, 10, 10, 12, 0))
    item = _quadro(client, auth_headers, mes="2072-10", busca=marca)["itens"][0]
    assert item["aprovacoes"] == [{"nome": _nome(db, id_vice), "cargo": "2º Tesoureiro", "data": item["aprovacoes"][0]["data"], "por_delegacao": True}]


def test_aprovada_e_depois_a_faixa_inativada_continua_com_as_assinaturas_que_teve(client, auth_headers, db):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    id_faixa = _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=731, valor_maximo=734)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    pedido = _pedido(client, auth_headers, conta, marca, 732)
    r = client.post(f"{ROTA}{pedido}/aprovar", headers=tesoureiro)
    assert r.status_code == 200, r.text
    r = client.put(f"/api/alcadas-aprovacao/{id_faixa}/ativo?ativo=false", headers=auth_headers)
    assert r.status_code == 200, r.text
    _mudar_data(db, pedido, datetime(2072, 11, 10, 12, 0))

    item = _quadro(client, auth_headers, mes="2072-11", busca=marca)["itens"][0]
    # o cartão nunca mostra "1 de 0" nem "sem alçada" num pedido aprovado: valem as assinaturas que ele teve
    assert item["etapa"] == "aprovada"
    assert item["exigidas"] == 1 and len(item["aprovacoes"]) == 1


def test_sem_faixa_para_o_valor_ninguem_pode_aprovar(client, auth_headers, db, monkeypatch):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    marca = _marca()
    pedido = _pedido(client, auth_headers, conta, marca, 719)
    _mudar_data(db, pedido, datetime(2072, 12, 10, 12, 0))
    # o banco dos testes tem uma faixa "sem teto" de outro teste: aqui se finge que nenhuma faixa ativa cobre o valor
    monkeypatch.setattr(compras_service, "_alcadas_ativas", lambda _db: [])
    item = _quadro(client, auth_headers, mes="2072-12", busca=marca)["itens"][0]
    assert item["etapa"] == "esperando"
    assert item["exigidas"] is None and item["alcada"] is None
    assert item["posso_aprovar"] is False


def test_faltam_cotacoes_e_as_cotacoes_vem_com_o_fornecedor(client, auth_headers, db):
    client.put("/api/configuracoes/VALOR_MINIMO_EXIGE_COTACAO", json={"valor": "1000"}, headers=auth_headers)
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    fornecedor = _criar_fornecedor(client, auth_headers, f"97{uuid.uuid4().int % 100:02d}")
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=1751, valor_maximo=1759)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    pedido = _pedido(client, auth_headers, conta, marca, 1755)
    _mudar_data(db, pedido, datetime(2073, 1, 10, 12, 0))

    def item():
        return _quadro(client, tesoureiro, mes="2073-01", busca=marca)["itens"][0]

    assert item()["faltam_cotacoes"] == 2 and item()["cotacoes"] == []
    r = client.post(f"{ROTA}{pedido}/cotacoes", json={"id_fornecedor": fornecedor, "valor": 1755}, headers=auth_headers)
    assert r.status_code == 200, r.text
    depois = item()
    assert depois["faltam_cotacoes"] == 1
    assert [(c["fornecedor"], Decimal(str(c["valor"]))) for c in depois["cotacoes"]] == [("Fornecedor Teste Compras", Decimal("1755"))]
    # o "posso aprovar" é de quem pode assinar; as cotações que faltam vêm à parte (a tela mostra o aviso no lugar do botão)
    assert depois["posso_aprovar"] is True


def test_paga_vem_do_titulo_gerado(client, auth_headers, db, exercicio_financeiro_aberto):
    conta = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa")
    r = client.post("/plano-contas/", json={"codigo_contabil": f"C{uuid.uuid4().hex[:8]}", "descricao_conta": "Caixa do quadro", "tipo": "Ativo"},
                    headers=auth_headers)
    caixa = r.json()["id_conta"]
    marca = _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=756, valor_maximo=759)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    pedido = _pedido(client, auth_headers, conta, marca, 757)
    r = client.post(f"{ROTA}{pedido}/aprovar", headers=tesoureiro)
    assert r.status_code == 200, r.text
    id_titulo = r.json()["id_titulo_gerado"]
    comprovante = client.post(
        "/api/comprovantes/", files={"arquivo": ("nota.pdf", b"%PDF-1.4 conteudo", "application/pdf")}, headers=auth_headers,
    ).json()["comprovante"]
    r = client.post("/baixar-titulo/", json={
        "id_titulo": id_titulo, "valor_pago": 757, "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": caixa, "comprovante": comprovante,
    }, headers=auth_headers)
    assert r.status_code == 200, r.text
    _mudar_data(db, pedido, datetime(2073, 2, 10, 12, 0))

    item = _quadro(client, auth_headers, mes="2073-02", busca=marca)["itens"][0]
    assert item["status"] == "Aprovada", "o pedido continua gravado como Aprovada: a etapa Paga é lida do título"
    assert item["etapa"] == "paga"
    assert item["titulo"]["situacao"] == "Pago"
    assert item["titulo"]["pago_em"]


def test_quem_so_audita_nao_lista_nem_aprova(client, auth_headers, db):
    auditor = _usuario(db, "financeiro_auditar")
    assert client.get(ROTA).status_code == 401
    for parametros in ({}, {"mes": "2072-03"}, {"so_minha_assinatura": "true"}):
        r = client.get(ROTA, params=parametros, headers=auditor)
        assert r.status_code == 403
        assert r.json()["detail"] == "Sem permissão 'financeiro'."
    # 403 igual para o pedido que existe e o que não existe
    existente = _lista(client, auth_headers)[0]["id_solicitacao"]
    for id_pedido in (existente, 999_999_999):
        r = client.post(f"{ROTA}{id_pedido}/aprovar", headers=auditor)
        assert r.status_code == 403 and r.json()["detail"] == "Sem permissão 'financeiro'."


@pytest.mark.parametrize("mes", ["2072-13", "2072-00", "abc", "2072-3", "2072/03", "'; drop table solicitacoes_compra; --"])
def test_mes_invalido_e_recusado_com_a_mensagem_de_sempre(client, auth_headers, mes):
    r = client.get(ROTA, params={"mes": mes}, headers=auth_headers)
    assert r.status_code == 400
    assert r.json()["detail"] == "Mês inválido - use o formato AAAA-MM."


def test_lixo_nos_filtros_nao_quebra_nada(client, auth_headers):
    assert client.get(ROTA, params={"valor_min": "abc"}, headers=auth_headers).status_code == 422
    assert client.get(ROTA, params={"id_usuario_solicitante": "x"}, headers=auth_headers).status_code == 422
    r = client.get(ROTA, params={"mes": "2073-06", "busca": "'; drop table solicitacoes_compra; -- %_"}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["itens"] == []
    # a tabela continua lá
    assert client.get(ROTA, headers=auth_headers).status_code == 200


def test_quem_nao_tem_nome_cadastrado_aparece_sem_o_email(client, auth_headers, db, monkeypatch):
    """A conta de acesso sem associado não tem nome: a tela diz isso, e o e-mail da pessoa não vai para lugar nenhum de Compras nem da Visão geral."""
    conta, marca = _criar_conta(client, auth_headers, f"4.1.6.{uuid.uuid4().hex[:8]}", "Despesa"), _marca()
    _criar_alcada(client, auth_headers, ["TESOUREIRO"], valor_minimo=765, valor_maximo=769)
    _, tesoureiro = _criar_usuario_com_mandato(client, auth_headers, "TESOUREIRO")
    id_pedido = _pedido(client, _usuario(db, "financeiro"), conta, marca, 767)
    sem_nome = "Usuário sem nome cadastrado"

    item = next(i for i in _lista(client, tesoureiro) if i["id_solicitacao"] == id_pedido)
    assert (item["nome_solicitante"], item["cargo_solicitante"]) == (sem_nome, None)
    quadro = _quadro(client, tesoureiro, mes=datetime.utcnow().strftime("%Y-%m"))
    assert {"id_usuario": item["id_usuario_solicitante"], "nome": sem_nome} in quadro["solicitantes"]
    assert not [s["nome"] for s in quadro["solicitantes"] if "@" in s["nome"]]
    monkeypatch.setattr(financeiro_router, "_MAXIMO_DE_COMPRAS_NA_VISAO_GERAL", 100_000)  # o banco dos testes é um só
    geral = client.get("/api/financeiro/pendencias", headers=tesoureiro).json()["compras_para_aprovar"]["itens"]
    assert [i["solicitante"] for i in geral if i["id_solicitacao"] == id_pedido] == [sem_nome]
