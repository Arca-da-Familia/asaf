"""v1.3 - importação em lote (dedup por CPF exato e nome+nascimento, lote desfazível) e
exportação de dados pessoais (permissão própria, auditada)."""
import pytest

from tests.test_pessoas import _cpf_unico
from tests.apoio_auth import cabecalho_admin


def test_verificar_duplicidade_cpf_exato(client, auth_headers):
    cpf = _cpf_unico()
    client.post(
        "/associados-master/",
        json={
            "nome_completo": "Pessoa Existente", "cpf": cpf, "email_contato": "x@x.com",
            "telefone_whatsapp": "11900000000", "categoria": "Efetivo",
            "cep": "01000000", "logradouro": "Rua Teste", "numero": "1", "bairro": "Centro",
            "cidade": "Sao Paulo", "estado": "SP",
        }, headers=cabecalho_admin(client),
    )
    resposta = client.post(
        "/api/associados/verificar-duplicidade", headers=auth_headers,
        json={"linhas": [{"nome_completo": "Outro Nome Qualquer", "cpf": cpf}]},
    )
    assert resposta.status_code == 200
    assert resposta.json()["resultados"][0]["tipo"] == "cpf_exato"


def test_verificar_duplicidade_nome_e_nascimento(client, auth_headers):
    client.post(
        "/associados-master/",
        json={
            "nome_completo": "João da Silva Sauro", "cpf": _cpf_unico(), "email_contato": "x@x.com",
            "telefone_whatsapp": "11900000000", "categoria": "Efetivo",
            "cep": "01000000", "logradouro": "Rua Teste", "numero": "1", "bairro": "Centro",
            "cidade": "Sao Paulo", "estado": "SP", "data_nascimento": "1990-05-10",
        }, headers=cabecalho_admin(client),
    )
    resposta = client.post(
        "/api/associados/verificar-duplicidade", headers=auth_headers,
        json={"linhas": [{"nome_completo": "joao da silva sauro", "cpf": _cpf_unico(), "data_nascimento": "1990-05-10"}]},
    )
    assert resposta.json()["resultados"][0]["tipo"] == "nome_e_nascimento"


def test_importar_lote_cria_associados_com_matricula(client, auth_headers):
    linhas = [
        {"nome_completo": "Lote Um", "cpf": _cpf_unico(), "categoria": "Efetivo", "resolucao": "nova"},
        {"nome_completo": "Lote Dois", "cpf": _cpf_unico(), "categoria": "Efetivo", "resolucao": "nova"},
    ]
    resposta = client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": linhas})
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["criados"] == 2
    assert corpo["ignorados"] == 0
    assert corpo["erros"] == []
    assert corpo["id_lote"] > 0


def test_importar_lote_com_duplicidade_gera_erro_e_nao_trava_o_resto(client, auth_headers):
    cpf_existente = _cpf_unico()
    client.post(
        "/associados-master/",
        json={
            "nome_completo": "Já Cadastrado", "cpf": cpf_existente, "email_contato": "x@x.com",
            "telefone_whatsapp": "11900000000", "categoria": "Efetivo",
            "cep": "01000000", "logradouro": "Rua Teste", "numero": "1", "bairro": "Centro",
            "cidade": "Sao Paulo", "estado": "SP",
        }, headers=cabecalho_admin(client),
    )
    linhas = [
        {"nome_completo": "Duplicado", "cpf": cpf_existente, "categoria": "Efetivo", "resolucao": "nova"},
        {"nome_completo": "Linha Boa", "cpf": _cpf_unico(), "categoria": "Efetivo", "resolucao": "nova"},
    ]
    resposta = client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": linhas})
    corpo = resposta.json()
    assert corpo["criados"] == 1
    assert len(corpo["erros"]) == 1
    assert corpo["erros"][0]["indice"] == 0


def test_importar_lote_ignorar_linha(client, auth_headers):
    linhas = [{"nome_completo": "Vou Ser Ignorado", "cpf": _cpf_unico(), "resolucao": "ignorar"}]
    resposta = client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": linhas})
    corpo = resposta.json()
    assert corpo["criados"] == 0
    assert corpo["ignorados"] == 1


def test_desfazer_lote_remove_associados_criados(client, auth_headers):
    linhas = [{"nome_completo": "Desfazer Teste", "cpf": _cpf_unico(), "categoria": "Efetivo", "resolucao": "nova"}]
    importado = client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": linhas}).json()
    id_lote = importado["id_lote"]

    resposta = client.post(f"/api/associados/importar-lote/{id_lote}/desfazer", headers=auth_headers)
    assert resposta.status_code == 200, resposta.text

    busca = client.get("/api/associados/busca-simples", headers=cabecalho_admin(client)).json()
    assert not any(a["nome_completo"] == "Desfazer Teste" for a in busca)

    segunda_vez = client.post(f"/api/associados/importar-lote/{id_lote}/desfazer", headers=auth_headers)
    assert segunda_vez.status_code == 400


def test_exportar_funciona_para_quem_tem_a_permissao(client, auth_headers):
    resposta = client.get("/api/associados/exportar?colunas=nome_completo,cpf", headers=auth_headers)
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    assert corpo["colunas"] == ["nome_completo", "cpf"]
    assert isinstance(corpo["linhas"], list)


def test_exportar_e_negado_para_nivel_sem_a_permissao_propria(client, auth_headers):
    # Diretoria (id_nivel=2 no seed padrão) tem "associados" mas NÃO "exportar_dados_pessoais"
    # de propósito (v1.3 - permissão separada, mais restrita) - "ver como" Diretoria confirma
    # que o próprio nível não alcança a exportação, sem precisar criar um segundo usuário.
    impersonar = client.post("/auth/impersonar/2", headers=auth_headers)
    assert impersonar.status_code == 200, impersonar.text
    token_impersonado = impersonar.json()["access_token"]
    resposta = client.get(
        "/api/associados/exportar?colunas=nome_completo",
        headers={"Authorization": f"Bearer {token_impersonado}"},
    )
    assert resposta.status_code == 403


def test_exportar_coluna_desconhecida_e_recusada(client, auth_headers):
    resposta = client.get("/api/associados/exportar?colunas=nome_completo,senha_hash", headers=auth_headers)
    assert resposta.status_code == 422


def test_exportar_sem_autenticacao_falha(client):
    resposta = client.get("/api/associados/exportar?colunas=nome_completo")
    assert resposta.status_code == 401


def test_erro_interno_numa_linha_nao_vai_para_a_tela(client, auth_headers, monkeypatch):
    """v7.4a (achado do CodeQL, `py/stack-trace-exposure`): a mensagem interna do erro (do banco, com nome de tabela e valores) fica só no registro do
    servidor; a tela recebe uma explicação simples."""
    from app.routers import importacao

    def _quebra(_db):
        raise RuntimeError('(psycopg.errors.UniqueViolation) duplicate key value violates unique constraint "pessoas_cpf_key" DETAIL: Key (cpf)=(123)')

    monkeypatch.setattr(importacao, "proximo_numero_matricula", _quebra)
    linhas = [{"nome_completo": "Linha Que Quebra", "cpf": _cpf_unico(), "categoria": "Efetivo", "resolucao": "nova"}]
    corpo = client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": linhas}).json()
    assert corpo["criados"] == 0 and len(corpo["erros"]) == 1
    motivo = corpo["erros"][0]["motivo"]
    assert "Não foi possível cadastrar esta linha" in motivo
    assert "psycopg" not in motivo and "pessoas_cpf_key" not in motivo and "DETAIL" not in motivo


# ------------------------------------------------------------------ v9.6x: a prévia confere o mesmo que a gravação
def _conferir(client, auth_headers, *linhas):
    r = client.post("/api/associados/verificar-duplicidade", headers=auth_headers, json={
        "linhas": [{"nome_completo": f"Pessoa Conferida {cpf}", "cpf": cpf, **linha} for linha in linhas for cpf in [_cpf_unico()]]})
    assert r.status_code == 200, r.text
    return r.json()["resultados"]


def _importar(client, auth_headers, **linha):
    return client.post("/api/associados/importar-lote", headers=auth_headers, json={"linhas": [{"nome_completo": "Pessoa Conferida", "cpf": _cpf_unico(), **linha}]})


@pytest.mark.parametrize("campo,valor", [
    ("email_contato", "nao tem"), ("email_contato", "joao@gmail"), ("email_contato", "a..b@example.org"), ("telefone_whatsapp", "99123-4567"), ("telefone_whatsapp", "não tem"),
])
def test_contato_ruim_e_apontado_na_previa_e_a_pessoa_entra_sem_ele(client, auth_headers, campo, valor):
    [linha] = _conferir(client, auth_headers, {campo: valor, "data_admissao": "2016-03-31"})
    assert (linha["erro"], linha["descartados"]) == (None, [campo])
    assert _importar(client, auth_headers, **{campo: valor}).status_code == 422, "a prévia e a gravação têm de concordar"


@pytest.mark.parametrize("linha,motivo", [
    ({"data_admissao": "0201-06-15"}, "antiga demais"), ({"data_nascimento": "1875-01-01"}, "nascimento"), ({"cpf": "11144477700"}, "CPF"), ({"nome_completo": " A "}, "nome"),
    ({"email_contato": "nao tem", "data_admissao": "0201-06-15"}, "antiga demais"),
])
def test_data_cpf_e_nome_ruins_continuam_recusados_e_a_previa_diz_o_motivo(client, auth_headers, linha, motivo):
    [conferida] = _conferir(client, auth_headers, linha)
    assert motivo in conferida["erro"] and "Value error" not in conferida["erro"]
    assert _importar(client, auth_headers, **linha).status_code == 422


def test_a_previa_acha_o_cpf_ja_cadastrado_escrito_com_pontos(client, auth_headers):
    cpf = _cpf_unico()
    assert _importar(client, auth_headers, cpf=cpf).json()["criados"] == 1
    [linha] = _conferir(client, auth_headers, {"cpf": f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"})
    assert linha["tipo"] == "cpf_exato"
