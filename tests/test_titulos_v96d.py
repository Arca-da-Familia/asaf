"""v9.6d - Títulos do Financeiro (escolhas do Presidente, rodada 7): a página do título (`GET /api/titulos/{id}`), o título novo com a chave de envio
(`POST /api/titulos/`), a entrada que já aconteceu (`POST /api/entradas/registrar`), a saída registrada numa transação só e o "em atraso" da lista.

O que é dinheiro e tem de estar provado aqui:
  - lançar e dar a baixa é uma coisa só: uma falha forçada no meio não deixa nem o título, nem o lançamento, nem a Auditoria pela metade;
  - o mesmo envio (a mesma chave) que chega duas vezes não lança em dobro (nem o título, nem a baixa parcial);
  - quem só audita (Conselho Fiscal) não abre nem lança pelas rotas novas;
  - "em atraso" é no dia de Belém, não no dia do servidor.

Anos de teste: 2061 e 2062 (nenhum outro teste usa)."""
import json
import uuid
from datetime import date, datetime

import pytest

from app.models.core import AuditLog
from app.models.financeiro import LancamentoContabil, NegociacaoDivida, PlanoDeContribuicao, TituloFinanceiro
from tests.test_antifraude import _criar_conta
from tests.test_compras import _criar_fornecedor
from tests.test_documentos_institucionais import _usuario
from tests.test_registrar_saida import _anexo, _hoje
from tests.test_situacao import _criar_associado


def _chave() -> str:
    return str(uuid.uuid4())


def _descricao(prefixo: str) -> str:
    return f"{prefixo} {uuid.uuid4().hex[:10]}"


def _entrada(receita: int, banco: int, **ajustes) -> dict:
    base = {
        "id_conta_contabil": receita, "descricao": _descricao("Oferta do culto"), "valor": "250.75",
        "data_vencimento": "2061-03-10", "data_recebimento": _hoje().isoformat(), "forma_pagamento": "Pix",
        "id_conta_contabil_contrapartida": banco,
    }
    base.update(ajustes)
    return base


def _titulo_novo(conta: int, tipo: str = "A Receber", **ajustes) -> dict:
    base = {"tipo_titulo": tipo, "id_conta_contabil": conta, "descricao": _descricao("Aluguel do salão"), "valor_original": "300.00", "data_vencimento": "2061-04-15"}
    base.update(ajustes)
    return base


def _contar(db, descricao: str) -> tuple[int, int, int]:
    """Quantos títulos, lançamentos e entradas na Auditoria existem com esta descrição (a sessão do teste lê o que está gravado de fato)."""
    db.expire_all()
    titulos = db.query(TituloFinanceiro).filter(TituloFinanceiro.descricao == descricao).count()
    lancamentos = db.query(LancamentoContabil).filter(LancamentoContabil.historico.like(f"%{descricao}%")).count()
    auditoria = db.query(AuditLog).filter(AuditLog.dados_depois.like(f"%{descricao}%")).count()
    return titulos, lancamentos, auditoria


def _trilha(client, auth_headers, tabela: str, acao: str) -> list[dict]:
    return client.get(f"/api/auditoria/?tabela_afetada={tabela}&acao={acao}&por_pagina=100", headers=auth_headers).json()["entradas"]


# ==========================================
# A ENTRADA QUE JÁ ACONTECEU
# ==========================================
def test_a_entrada_ja_recebida_e_lancada_e_baixada_de_uma_vez(client, auth_headers, exercicio_financeiro_aberto):
    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    pedido = _entrada(receita, banco, chave_idempotencia=_chave())
    r = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["mensagem"] == "Entrada registrada." and corpo["id_lancamento"] and corpo["numero_sequencial"]

    titulo = next(t for t in client.get("/api/titulos/?mes=2061-03", headers=auth_headers).json() if t["id_titulo"] == corpo["id_titulo"])
    assert titulo["tipo_titulo"] == "A Receber" and titulo["status"] == "Pago" and float(titulo["saldo_devedor"]) == 0
    assert float(titulo["valor_original"]) == 250.75 and titulo["em_atraso"] is False and titulo["id_fornecedor"] is None

    # a página do título: a origem é a entrada registrada, e a baixa diz forma, data e a conta onde o dinheiro entrou
    pagina = client.get(f"/api/titulos/{corpo['id_titulo']}", headers=auth_headers).json()
    assert pagina["origem"]["tipo"] == "entrada_registrada" and pagina["pode_dar_baixa"] is False
    assert len(pagina["baixas"]) == 1
    baixa = pagina["baixas"][0]
    assert baixa["forma_pagamento"] == "Pix" and baixa["data"] == _hoje().isoformat() and baixa["conta"]["id_conta"] == banco
    assert float(baixa["valor"]) == 250.75 and baixa["estornado"] is False
    assert pagina["lancado_por"] and pagina["auditoria"]["situacao"] == "Pendente"

    # a Auditoria: a entrada registrada (com rótulo próprio) e a baixa, as duas gravadas na mesma transação
    entrada = next(e for e in _trilha(client, auth_headers, "titulos_financeiros", "REGISTRAR_ENTRADA") if e["id_registro_afetado"] == corpo["id_titulo"])
    assert entrada["rotulo_acao"] == "Entrada registrada"
    dados = json.loads(entrada["dados_depois"])
    assert dados["valor"] == "250.75" and dados["forma_pagamento"] == "Pix" and dados["id_lancamento"] == corpo["id_lancamento"]
    assert dados["chave_idempotencia"] == pedido["chave_idempotencia"]
    assert any(e["id_registro_afetado"] == corpo["id_lancamento"] for e in _trilha(client, auth_headers, "lancamentos_contabeis", "BAIXA_TITULO"))


def test_a_entrada_recusa_em_portugues_o_que_falta_ou_esta_errado(client, auth_headers, exercicio_financeiro_aberto):
    receita, banco, despesa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Despesa")
    casos = {
        "valor zero": ({"valor": "0"}, 422, "maior que zero"),
        "descrição curta": ({"descricao": "ab"}, 422, "Descreva"),
        "sem forma": ({"forma_pagamento": "  "}, 422, "forma de pagamento"),
        "recebido no futuro": ({"data_recebimento": "2062-01-10"}, 422, "futuro"),
        "categoria que não é receita": ({"id_conta_contabil": despesa}, 400, "Receita"),
        "contrapartida que não é banco nem caixa": ({"id_conta_contabil_contrapartida": receita}, 400, "Ativo"),
        "chave de envio inválida": ({"chave_idempotencia": "curta%"}, 422, "Chave de envio"),
    }
    for nome, (ajuste, codigo, trecho) in casos.items():
        pedido = _entrada(receita, banco, **ajuste)
        r = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
        assert r.status_code == codigo, (nome, r.text)
        assert trecho in r.text, (nome, r.text)


def test_o_comprovante_e_exigido_quando_o_tipo_da_conta_pede_e_nada_fica_gravado(client, auth_headers, exercicio_financeiro_aberto, monkeypatch, db):
    from app.services import contabilidade

    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    original = contabilidade.exige_comprovante
    # a associação ligou o comprovante obrigatório também para Receita (catálogo `tipo_conta_contabil`)
    monkeypatch.setattr(contabilidade, "exige_comprovante", lambda sessao, tipo: True if tipo == "Receita" else original(sessao, tipo))

    pedido = _entrada(receita, banco)
    r = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
    assert r.status_code == 400 and "Comprovante obrigatório" in r.json()["detail"]
    assert _contar(db, pedido["descricao"]) == (0, 0, 0)

    r = client.post("/api/entradas/registrar", json={**pedido, "comprovante": _anexo(client, auth_headers)}, headers=auth_headers)
    assert r.status_code == 200, r.text
    pagina = client.get(f"/api/titulos/{r.json()['id_titulo']}", headers=auth_headers).json()
    assert pagina["baixas"][0]["comprovante"].startswith("/uploads/comprovantes/") and pagina["exige_comprovante"] is True


# ==========================================
# UMA TRANSAÇÃO SÓ (falha forçada no meio)
# ==========================================
class _FalhaForcada(RuntimeError):
    pass


def _enviar_e_ver_quebrar(client, rota: str, pedido: dict, headers: dict, quebrou: list) -> None:
    """A falha forçada vira o 500 de sempre ("Nada foi perdido", app/main.py), e foi ELA que aconteceu (não outra recusa no caminho)."""
    r = client.post(rota, json=pedido, headers=headers)
    assert r.status_code == 500 and "Nada foi perdido" in r.json()["detail"], r.text
    assert quebrou, "a falha forçada não chegou a acontecer"


def test_falha_no_meio_da_entrada_nao_deixa_titulo_lancamento_nem_auditoria(client, auth_headers, exercicio_financeiro_aberto, monkeypatch, db):
    from app.services import titulos as titulos_service

    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    original = titulos_service.registrar_auditoria
    quebrou = []

    def _quebra_no_registro_da_entrada(sessao, usuario, tabela, acao, *args, **kwargs):
        # a baixa já foi aplicada e o lançamento já existe na transação: é o ponto mais perigoso para quebrar
        if acao == "REGISTRAR_ENTRADA":
            quebrou.append(acao)
            raise _FalhaForcada("queda simulada depois da baixa")
        return original(sessao, usuario, tabela, acao, *args, **kwargs)

    monkeypatch.setattr(titulos_service, "registrar_auditoria", _quebra_no_registro_da_entrada)
    pedido = _entrada(receita, banco, chave_idempotencia=_chave())
    _enviar_e_ver_quebrar(client, "/api/entradas/registrar", pedido, auth_headers, quebrou)
    assert _contar(db, pedido["descricao"]) == (0, 0, 0)

    # a chave não ficou "gasta": quando o sistema volta, o mesmo envio passa (uma vez)
    monkeypatch.setattr(titulos_service, "registrar_auditoria", original)
    r = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert _contar(db, pedido["descricao"])[:2] == (1, 1)


def test_falha_no_lancamento_da_saida_registrada_nao_deixa_nada(client, auth_headers, exercicio_financeiro_aberto, monkeypatch, db):
    from app.services import contabilidade

    despesa, banco = _criar_conta(client, auth_headers, "Despesa"), _criar_conta(client, auth_headers, "Ativo")
    fornecedor = _criar_fornecedor(client, auth_headers, uuid.uuid4().int % 90000 + 10000)

    quebrou = []

    def _quebra(*args, **kwargs):
        quebrou.append("criar_lancamento")
        raise _FalhaForcada("queda simulada no lançamento")

    monkeypatch.setattr(contabilidade, "criar_lancamento", _quebra)
    descricao = _descricao("Conta de energia")
    pedido = {
        "id_conta_contabil": despesa, "descricao": descricao, "valor": "98.10", "data_despesa": _hoje().isoformat(),
        "data_pagamento": _hoje().isoformat(), "forma_pagamento": "Boleto", "id_conta_contabil_contrapartida": banco, "id_fornecedor": fornecedor,
        "nota_fiscal": _anexo(client, auth_headers), "comprovante": _anexo(client, auth_headers),
    }
    _enviar_e_ver_quebrar(client, "/api/saidas/registrar", pedido, auth_headers, quebrou)
    assert _contar(db, descricao) == (0, 0, 0)


def test_a_saida_recusada_na_baixa_nao_deixa_o_titulo_e_responde_como_antes(client, auth_headers, exercicio_financeiro_aberto, db):
    despesa, receita = _criar_conta(client, auth_headers, "Despesa"), _criar_conta(client, auth_headers, "Receita")
    fornecedor = _criar_fornecedor(client, auth_headers, uuid.uuid4().int % 90000 + 10000)
    descricao = _descricao("Material de escritório")
    pedido = {
        "id_conta_contabil": despesa, "descricao": descricao, "valor": "45.00", "data_despesa": _hoje().isoformat(),
        "data_pagamento": _hoje().isoformat(), "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": receita, "id_fornecedor": fornecedor,
        "nota_fiscal": _anexo(client, auth_headers), "comprovante": _anexo(client, auth_headers),
    }
    r = client.post("/api/saidas/registrar", json=pedido, headers=auth_headers)
    assert r.status_code == 400 and "Caixa/Banco" in r.json()["detail"]
    assert _contar(db, descricao) == (0, 0, 0)


# ==========================================
# O ENVIO REPETIDO (clique duplo)
# ==========================================
def test_o_mesmo_envio_duas_vezes_nao_lanca_em_dobro(client, auth_headers, exercicio_financeiro_aberto, db):
    receita, banco, despesa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Despesa")

    # a entrada que já aconteceu
    pedido = _entrada(receita, banco, chave_idempotencia=_chave())
    primeira = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
    segunda = client.post("/api/entradas/registrar", json=pedido, headers=auth_headers)
    assert primeira.status_code == 200, primeira.text
    assert segunda.status_code == 409 and segunda.json()["detail"]["id_titulo"] == primeira.json()["id_titulo"]
    assert "já foi registrado" in segunda.json()["detail"]["mensagem"]
    assert _contar(db, pedido["descricao"])[:2] == (1, 1)

    # o título que ainda vai vencer
    novo = _titulo_novo(despesa, "A Pagar", chave_idempotencia=_chave())
    assert client.post("/api/titulos/", json=novo, headers=auth_headers).status_code == 200
    assert client.post("/api/titulos/", json=novo, headers=auth_headers).status_code == 409
    assert _contar(db, novo["descricao"])[0] == 1

    # a saída registrada
    fornecedor = _criar_fornecedor(client, auth_headers, uuid.uuid4().int % 90000 + 10000)
    saida = {
        "id_conta_contabil": despesa, "descricao": _descricao("Gás de cozinha"), "valor": "120.00", "data_despesa": _hoje().isoformat(),
        "data_pagamento": _hoje().isoformat(), "forma_pagamento": "Dinheiro", "id_conta_contabil_contrapartida": banco, "id_fornecedor": fornecedor,
        "nota_fiscal": _anexo(client, auth_headers), "comprovante": _anexo(client, auth_headers), "chave_idempotencia": _chave(),
    }
    assert client.post("/api/saidas/registrar", json=saida, headers=auth_headers).status_code == 200
    assert client.post("/api/saidas/registrar", json=saida, headers=auth_headers).status_code == 409
    assert _contar(db, saida["descricao"])[:2] == (1, 1)

    # sem chave, as rotas continuam como sempre foram (o painel publicado e as rotas antigas não mandam chave)
    sem_chave = _titulo_novo(receita)
    assert client.post("/api/titulos/", json=sem_chave, headers=auth_headers).status_code == 200
    assert client.post("/api/titulos/", json=sem_chave, headers=auth_headers).status_code == 200
    assert _contar(db, sem_chave["descricao"])[0] == 2


def test_a_mesma_baixa_parcial_duas_vezes_nao_paga_em_dobro(client, auth_headers, exercicio_financeiro_aberto):
    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    id_titulo = client.post("/api/titulos/", json=_titulo_novo(receita, valor_original="200.00"), headers=auth_headers).json()["id_titulo"]
    baixa = {"id_titulo": id_titulo, "valor_pago": "80.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco, "chave_idempotencia": _chave()}

    primeira = client.post("/baixar-titulo/", json=baixa, headers=auth_headers)
    assert primeira.status_code == 200, primeira.text
    assert float(primeira.json()["saldo_restante"]) == 120.0
    segunda = client.post("/baixar-titulo/", json=baixa, headers=auth_headers)
    assert segunda.status_code == 409 and segunda.json()["detail"]["id_lancamento"] == primeira.json()["id_lancamento"]

    pagina = client.get(f"/api/titulos/{id_titulo}", headers=auth_headers).json()
    assert float(pagina["saldo_devedor"]) == 120.0 and len(pagina["baixas"]) == 1 and pagina["status"] == "Pendente" and pagina["pode_dar_baixa"] is True

    # outra baixa (outra chave) é outra baixa de verdade
    outra = client.post("/baixar-titulo/", json={**baixa, "chave_idempotencia": _chave()}, headers=auth_headers)
    assert outra.status_code == 200 and float(outra.json()["saldo_restante"]) == 40.0


def test_envios_ao_mesmo_tempo_com_a_mesma_chave_lancam_uma_vez(client, auth_headers, exercicio_financeiro_aberto, db):
    from concurrent.futures import ThreadPoolExecutor

    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    pedido = _entrada(receita, banco, chave_idempotencia=_chave())
    with ThreadPoolExecutor(max_workers=3) as grupo:
        respostas = list(grupo.map(lambda _: client.post("/api/entradas/registrar", json=pedido, headers=auth_headers), range(3)))
    assert sorted(r.status_code for r in respostas) == [200, 409, 409]
    assert _contar(db, pedido["descricao"])[:2] == (1, 1)


# ==========================================
# O TÍTULO NOVO (POST /api/titulos/)
# ==========================================
def test_o_titulo_novo_entra_pendente_com_a_chave_na_auditoria(client, auth_headers, exercicio_financeiro_aberto):
    receita, despesa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Despesa")
    fornecedor = _criar_fornecedor(client, auth_headers, uuid.uuid4().int % 90000 + 10000)
    pedido = _titulo_novo(despesa, "A Pagar", id_fornecedor=fornecedor, chave_idempotencia=_chave())
    r = client.post("/api/titulos/", json=pedido, headers=auth_headers)
    assert r.status_code == 200, r.text
    id_titulo = r.json()["id_titulo"]

    titulo = next(t for t in client.get("/api/titulos/?mes=2061-04", headers=auth_headers).json() if t["id_titulo"] == id_titulo)
    assert titulo["status"] == "Pendente" and titulo["id_fornecedor"] == fornecedor and titulo["data_vencimento"] == "2061-04-15"
    pagina = client.get(f"/api/titulos/{id_titulo}", headers=auth_headers).json()
    assert pagina["origem"]["tipo"] == "manual" and pagina["fornecedor"]["id_fornecedor"] == fornecedor and pagina["baixas"] == []
    assert pagina["categoria"]["id_conta"] == despesa and pagina["exige_comprovante"] is True and pagina["pode_dar_baixa"] is True

    criacao = next(e for e in _trilha(client, auth_headers, "titulos_financeiros", "CREATE") if e["id_registro_afetado"] == id_titulo)
    assert json.loads(criacao["dados_depois"])["chave_idempotencia"] == pedido["chave_idempotencia"]

    recusas = {
        "de quem: os dois": ({"id_associado": 1, "id_fornecedor": fornecedor}, 422, "OU"),
        "conta de receita num título a pagar": ({"id_conta_contabil": receita}, 400, "Despesa"),
        "tipo que não existe": ({"tipo_titulo": "Outro"}, 400, "A Pagar"),
        "descrição curta": ({"descricao": "x"}, 422, "Descreva"),
        "conta que não existe": ({"id_conta_contabil": 99999999}, 404, "não encontrada"),
    }
    for nome, (ajuste, codigo, trecho) in recusas.items():
        r = client.post("/api/titulos/", json=_titulo_novo(despesa, "A Pagar", **ajuste), headers=auth_headers)
        assert r.status_code == codigo, (nome, r.text)
        assert trecho in r.text, (nome, r.text)
    # e o contrário: conta de despesa num título a receber
    r = client.post("/api/titulos/", json=_titulo_novo(despesa, "A Receber"), headers=auth_headers)
    assert r.status_code == 400 and "Receita" in r.json()["detail"], r.text


def test_o_titulo_novo_recusa_a_conta_sintetica(client, auth_headers, exercicio_financeiro_aberto):
    codigo_pai = f"R{uuid.uuid4().hex[:8]}"
    pai = client.post("/plano-contas/", json={"codigo_contabil": codigo_pai, "descricao_conta": "Receitas de teste v9.6d", "tipo": "Receita"}, headers=auth_headers)
    assert pai.status_code == 200, pai.text
    filha = client.post(
        "/plano-contas/", json={"codigo_contabil": f"{codigo_pai}.1", "descricao_conta": "Ofertas v9.6d", "tipo": "Receita", "codigo_contabil_pai": codigo_pai},
        headers=auth_headers,
    )
    assert filha.status_code == 200, filha.text
    r = client.post("/api/titulos/", json=_titulo_novo(pai.json()["id_conta"]), headers=auth_headers)
    assert r.status_code == 400 and "sintética" in r.json()["detail"]


# ==========================================
# A PÁGINA DO TÍTULO: a origem
# ==========================================
def test_a_pagina_do_titulo_diz_de_onde_ele_veio(client, auth_headers, exercicio_financeiro_aberto, db):
    receita = _criar_conta(client, auth_headers, "Receita")
    plano = PlanoDeContribuicao(categoria="Efetivo", descricao=f"Plano de teste v9.6d {uuid.uuid4().hex[:6]}", periodicidade="Mensal", dia_vencimento=10, id_conta_contabil=receita)
    db.add(plano)
    db.flush()
    mensalidade = TituloFinanceiro(
        tipo_titulo="A Receber", id_conta_contabil=receita, descricao=_descricao("Mensalidade"), valor_original=50, saldo_devedor=50,
        data_vencimento=datetime(2062, 7, 10), id_plano_contribuicao=plano.id_plano, competencia="2062-07",
    )
    db.add(mensalidade)
    db.commit()

    pagina = client.get(f"/api/titulos/{mensalidade.id_titulo}", headers=auth_headers).json()
    assert pagina["origem"]["tipo"] == "mensalidade" and pagina["origem"]["competencia"] == "2062-07"
    assert "julho de 2062" in pagina["origem"]["detalhe"] and plano.descricao in pagina["origem"]["detalhe"]

    id_associado = _criar_associado(client)["id_associado"]
    negociacao = NegociacaoDivida(id_associado=id_associado, valor_total=100, quantidade_parcelas=2, termo="Termo de teste v9.6d")
    db.add(negociacao)
    db.flush()
    parcelas = [
        TituloFinanceiro(
            tipo_titulo="A Receber", id_conta_contabil=receita, id_associado=id_associado, descricao=_descricao("Parcela"), valor_original=50,
            saldo_devedor=50, data_vencimento=datetime(2062, mes, 5), id_negociacao_parcela=negociacao.id_negociacao,
        )
        for mes in (8, 9)
    ]
    db.add_all(parcelas)
    db.commit()
    pagina = client.get(f"/api/titulos/{parcelas[1].id_titulo}", headers=auth_headers).json()
    assert pagina["origem"]["tipo"] == "parcela" and pagina["origem"]["detalhe"].startswith("Parcela 2 de 2")
    assert pagina["associado"]["id_associado"] == id_associado and float(pagina["credito_disponivel"]) == 0

    assert client.get("/api/titulos/99999999", headers=auth_headers).status_code == 404


# ==========================================
# QUEM SÓ AUDITA NÃO OPERA
# ==========================================
def test_quem_so_audita_nao_abre_nem_lanca_pelas_rotas_novas(client, auth_headers, exercicio_financeiro_aberto, db):
    receita, banco, despesa = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo"), _criar_conta(client, auth_headers, "Despesa")
    fornecedor = _criar_fornecedor(client, auth_headers, uuid.uuid4().int % 90000 + 10000)
    id_titulo = client.post("/api/titulos/", json=_titulo_novo(receita), headers=auth_headers).json()["id_titulo"]
    auditor = _usuario(db, "financeiro_auditar")

    # a página do título: a mesma recusa para o título que existe e para o que não existe (nada se descobre pelo número)
    existe = client.get(f"/api/titulos/{id_titulo}", headers=auditor)
    nao_existe = client.get("/api/titulos/99999999", headers=auditor)
    assert existe.status_code == nao_existe.status_code == 403
    assert existe.json() == nao_existe.json() and "financeiro" in existe.json()["detail"]

    entrada = _entrada(receita, banco, chave_idempotencia=_chave())
    saida = {
        "id_conta_contabil": despesa, "descricao": _descricao("Saída do auditor"), "valor": "10.00", "data_despesa": _hoje().isoformat(),
        "data_pagamento": _hoje().isoformat(), "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco, "id_fornecedor": fornecedor,
        "nota_fiscal": _anexo(client, auth_headers), "comprovante": _anexo(client, auth_headers),
    }
    novo = _titulo_novo(receita)
    escritas = {
        "título novo (/api)": ("/api/titulos/", novo),
        "título novo (rota antiga)": ("/titulos/", novo),
        "entrada já recebida": ("/api/entradas/registrar", entrada),
        "saída já paga": ("/api/saidas/registrar", saida),
        "baixa": ("/baixar-titulo/", {"id_titulo": id_titulo, "valor_pago": "1.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco}),
    }
    for nome, (rota, corpo) in escritas.items():
        r = client.post(rota, json=corpo, headers=auditor)
        assert r.status_code == 403, (nome, r.status_code, r.text)
        assert "financeiro" in r.json()["detail"], (nome, r.text)

    # nada do que ele tentou ficou gravado, e o título continua sem baixa
    for descricao in (novo["descricao"], entrada["descricao"], saida["descricao"]):
        assert _contar(db, descricao) == (0, 0, 0), descricao
    pagina = client.get(f"/api/titulos/{id_titulo}", headers=auth_headers).json()
    assert pagina["baixas"] == [] and pagina["status"] == "Pendente"
    assert client.get(f"/api/titulos/{id_titulo}").status_code == 401


# ==========================================
# A AUDITORIA NA MESMA TRANSAÇÃO (app/auditoria.py, `confirmar`)
# ==========================================
def test_registrar_auditoria_confirma_sozinha_por_padrao_e_so_acrescenta_com_confirmar_false(db):
    """Os chamadores antigos (todos, menos os quatro da v9.6d) não passam `confirmar` e continuam gravando na hora. Com `confirmar=False`, a entrada só
    entra na transação de quem chama: se ela for desfeita, a Auditoria não fica com um registro de algo que não aconteceu."""
    from app.auditoria import registrar_auditoria
    from app.database import SessaoLocal

    def _na_outra_sessao(marca: str) -> int:
        outra = SessaoLocal()
        try:
            return outra.query(AuditLog).filter(AuditLog.dados_depois.like(f"%{marca}%")).count()
        finally:
            outra.close()

    padrao = _descricao("auditoria-confirmada")
    registrar_auditoria(db, None, "titulos_financeiros", "CREATE", dados_depois={"marca": padrao})
    assert _na_outra_sessao(padrao) == 1  # gravada de fato: outra conexão já vê

    junto = _descricao("auditoria-na-transacao")
    registrar_auditoria(db, None, "titulos_financeiros", "CREATE", dados_depois={"marca": junto}, confirmar=False)
    assert any(isinstance(o, AuditLog) for o in db.new)  # só acrescentada à transação aberta
    assert _na_outra_sessao(junto) == 0
    db.rollback()
    assert _na_outra_sessao(junto) == 0 and _contar(db, junto)[2] == 0

    confirmada_depois = _descricao("auditoria-confirmada-por-quem-chama")
    registrar_auditoria(db, None, "titulos_financeiros", "CREATE", dados_depois={"marca": confirmada_depois}, confirmar=False)
    db.commit()
    assert _na_outra_sessao(confirmada_depois) == 1


# ==========================================
# EM ATRASO: o dia de Belém
# ==========================================
def test_em_atraso_e_contado_no_dia_de_belem_nao_no_do_servidor(client, auth_headers, exercicio_financeiro_aberto, monkeypatch, db):
    from app.services import lancamento_tardio

    receita, banco = _criar_conta(client, auth_headers, "Receita"), _criar_conta(client, auth_headers, "Ativo")
    venceu_ontem = client.post("/api/titulos/", json=_titulo_novo(receita, data_vencimento="2061-05-09"), headers=auth_headers).json()["id_titulo"]
    vence_hoje = client.post("/api/titulos/", json=_titulo_novo(receita, data_vencimento="2061-05-10"), headers=auth_headers).json()["id_titulo"]
    pago = client.post("/api/titulos/", json=_titulo_novo(receita, data_vencimento="2061-05-01", valor_original="10.00"), headers=auth_headers).json()["id_titulo"]
    r = client.post("/baixar-titulo/", json={"id_titulo": pago, "valor_pago": "10.00", "forma_pagamento": "Pix", "id_conta_contabil_contrapartida": banco}, headers=auth_headers)
    assert r.status_code == 200, r.text

    class _Relogio(datetime):
        @classmethod
        def utcnow(cls):
            # 02h00 UTC do dia 11 = 23h00 do dia 10 em Belém: para a associação ainda é dia 10
            return datetime(2061, 5, 11, 2, 0)

    monkeypatch.setattr(lancamento_tardio, "datetime", _Relogio)
    assert lancamento_tardio.hoje_da_associacao(db) == date(2061, 5, 10)

    lista = {t["id_titulo"]: t for t in client.get("/api/titulos/?mes=2061-05", headers=auth_headers).json()}
    assert lista[venceu_ontem]["em_atraso"] is True
    assert lista[vence_hoje]["em_atraso"] is False  # no dia do servidor (11) já estaria em atraso
    assert lista[pago]["em_atraso"] is False
    assert client.get(f"/api/titulos/{venceu_ontem}", headers=auth_headers).json()["em_atraso"] is True
    assert client.get(f"/api/titulos/{vence_hoje}", headers=auth_headers).json()["em_atraso"] is False

