"""v9.6t - a sessão é da senha com que se entrou. Trocar a senha encerra todas as sessões da conta, inclusive a que está sendo aberta ou renovada no
mesmo instante; de duas trocas ao mesmo tempo, só a primeira vale; e o erro da senha atual, nas telas de quem já entrou, conta no limite da entrada.

A troca acontece inteira DENTRO do outro pedido, no ponto marcado (`_no_meio`). O último teste solta fios de verdade, só no Postgres."""
import threading
import time

import pyotp
import pytest
from fastapi.testclient import TestClient

import app.routers.auth as rota_auth
from app.database import engine
from app.main import app
from app.models.core import AuditLog, CredencialWebAuthn, TokenAcesso, Usuario
from app.security import MAX_TENTATIVAS_LOGIN, REFRESH_COOKIE_NAME
from tests.apoio_auth import cabecalho_admin
from tests.test_conceder_acesso import _criar_ficha
from tests.test_seguranca_de_acesso import SESSAO_EXPIRADA, _login_com_o_refresh, _usuario_do_cpf

ANTIGA, NOVA = "SenhaDeAntes2026", "SenhaSoDoDono2026"


@pytest.fixture
def conta(client):
    """O CPF de uma conta nova, com a senha ANTIGA."""
    id_associado, cpf = _criar_ficha(client)
    r = client.post(f"/api/associados/{id_associado}/conceder-acesso", json={"email": f"{cpf}@troca.example.com", "senha_provisoria": ANTIGA}, headers=cabecalho_admin(client))
    assert r.status_code == 200, r.text
    return cpf


def _trocar(client, dono, atual=ANTIGA, nova=NOVA):
    cabecalho, refresh = dono
    return client.post(
        "/auth/senha/alterar", json={"senha_atual": atual, "senha_nova": nova}, headers={**cabecalho, "Cookie": f"{REFRESH_COOKIE_NAME}={refresh}"},
    )


def _no_meio(monkeypatch, nome: str, acao, antes: bool = False) -> list:
    """Faz `acao()` uma vez, dentro do pedido que chamar `nome` na rota de autenticação (depois dela, ou antes). Devolve onde fica a resposta."""
    original, respostas = getattr(rota_auth, nome), []

    def substituta(*args, **kwargs):
        if antes and not respostas:
            respostas.append(None)
            respostas[0] = acao()
        resultado = original(*args, **kwargs)
        if not antes and not respostas:
            respostas.append(None)
            respostas[0] = acao()
        return resultado

    monkeypatch.setattr(rota_auth, nome, substituta)
    return respostas


def _segue_com_a_senha_nova(client, db, cpf, dono, troca):
    """Sobra só a sessão de quem trocou, que segue no painel e renova."""
    assert troca.status_code == 200, troca.text
    assert client.get("/auth/perfil", headers={"Authorization": f"Bearer {troca.json()['access_token']}"}).status_code == 200
    db.expire_all()
    assert [t.token for t in db.query(TokenAcesso).filter(TokenAcesso.id_usuario == _usuario_do_cpf(db, cpf).id_usuario)] == [dono[1]]
    renovado = client.post("/auth/refresh", json={"refresh_token": dono[1]})
    assert client.get("/auth/perfil", headers={"Authorization": f"Bearer {renovado.json()['access_token']}"}).status_code == 200


def test_quem_esta_entrando_com_a_senha_de_antes_nao_entra(client, db, conta, monkeypatch):
    dono = _login_com_o_refresh(client, conta, ANTIGA)
    troca = _no_meio(monkeypatch, "verificar_senha", lambda: _trocar(client, dono))
    r = client.post("/auth/login", json={"cpf": conta, "senha": ANTIGA})
    # a mesma resposta de quem erra a senha, e fica na Auditoria como tal
    assert (r.status_code, r.json()) == (401, {"detail": "CPF ou senha inválidos."})
    assert "set-cookie" not in r.headers
    _segue_com_a_senha_nova(client, db, conta, dono, troca[0])
    ultima = db.query(AuditLog).filter(AuditLog.id_registro_afetado == _usuario_do_cpf(db, conta).id_usuario, AuditLog.acao.like("LOGIN%"))
    assert ultima.order_by(AuditLog.id_log.desc()).first().acao == "LOGIN_FALHA"
    assert client.post("/auth/login", json={"cpf": conta, "senha": NOVA}).status_code == 200


def test_quem_esta_renovando_a_sessao_de_antes_nao_fica_com_token_que_vale(client, db, conta, monkeypatch):
    _, refresh_do_outro = _login_com_o_refresh(client, conta, ANTIGA)
    dono = _login_com_o_refresh(client, conta, ANTIGA)
    troca = _no_meio(monkeypatch, "criar_access_token", lambda: _trocar(client, dono), antes=True)
    r = client.post("/auth/refresh", json={"refresh_token": refresh_do_outro})
    if r.status_code == 200:  # a renovação terminou antes da troca: o token é o da versão de antes, que já caiu
        perfil = client.get("/auth/perfil", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
        assert (perfil.status_code, perfil.json()) == (401, SESSAO_EXPIRADA)
    _segue_com_a_senha_nova(client, db, conta, dono, troca[0])
    assert client.post("/auth/refresh", json={"refresh_token": refresh_do_outro}).status_code == 401


def test_o_segundo_passo_iniciado_com_a_senha_de_antes_e_recusado(client, db, conta):
    dono = _login_com_o_refresh(client, conta, ANTIGA)
    usuario = _usuario_do_cpf(db, conta)
    usuario.mfa_secret, usuario.mfa_ativado = pyotp.random_base32(), True
    db.commit()
    codigo = pyotp.TOTP(usuario.mfa_secret)

    def primeiro_passo(senha):
        r = client.post("/auth/login", json={"cpf": conta, "senha": senha})
        assert r.status_code == 200 and r.json()["requer_mfa"] is True, r.text
        return r.json()["login_temp_token"]

    def segundo_passo(token):
        return client.post("/auth/login/mfa", json={"cpf": conta, "login_temp_token": token, "codigo_totp": codigo.now()})

    de_antes = primeiro_passo(ANTIGA)
    troca = _trocar(client, dono)
    r = segundo_passo(de_antes)
    assert (r.status_code, r.json()) == (401, SESSAO_EXPIRADA)
    _segue_com_a_senha_nova(client, db, conta, dono, troca)
    # com a senha nova, os dois passos valem (o código usado há pouco não vale de novo: é preciso o da janela seguinte)
    usuario = _usuario_do_cpf(db, conta)
    usuario.mfa_ultimo_passo_totp = None
    db.commit()
    assert segundo_passo(primeiro_passo(NOVA)).status_code == 200


def test_de_duas_trocas_ao_mesmo_tempo_so_a_primeira_vale(client, db, conta, monkeypatch):
    dono, outro = _login_com_o_refresh(client, conta, ANTIGA), _login_com_o_refresh(client, conta, ANTIGA)
    troca = _no_meio(monkeypatch, "verificar_senha", lambda: _trocar(client, dono))
    r = _trocar(client, outro, nova="SenhaDoOutro20262")
    assert (r.status_code, r.json()) == (401, SESSAO_EXPIRADA)
    _segue_com_a_senha_nova(client, db, conta, dono, troca[0])
    assert client.post("/auth/login", json={"cpf": conta, "senha": "SenhaDoOutro20262"}).status_code == 401
    assert client.post("/auth/login", json={"cpf": conta, "senha": NOVA}).status_code == 200


def test_o_autenticador_que_se_cadastrava_na_sessao_de_antes_nao_fica(client, db, conta, monkeypatch):
    usuario = _usuario_do_cpf(db, conta)
    usuario.senha_provisoria = False
    db.commit()
    dono, outro = _login_com_o_refresh(client, conta, ANTIGA), _login_com_o_refresh(client, conta, ANTIGA)
    segredo = pyotp.parse_uri(client.post("/auth/mfa/ativar", headers=outro[0]).json()["otpauth_uri"]).secret
    original, troca = pyotp.TOTP.verify, []

    def confere_e_para(self, *args, **kwargs):
        certo = original(self, *args, **kwargs)
        if not troca:
            troca.append(_trocar(client, dono))
        return certo

    monkeypatch.setattr(pyotp.TOTP, "verify", confere_e_para)
    r = client.post("/auth/mfa/confirmar", json={"codigo_totp": pyotp.TOTP(segredo).now()}, headers=outro[0])
    assert (r.status_code, r.json()) == (401, SESSAO_EXPIRADA)
    _segue_com_a_senha_nova(client, db, conta, dono, troca[0])
    assert _usuario_do_cpf(db, conta).mfa_ativado is False


def test_a_passkey_que_se_cadastrava_na_sessao_de_antes_nao_fica(client, db, conta, monkeypatch):
    from types import SimpleNamespace

    from app.security import criar_webauthn_pending_token

    usuario = _usuario_do_cpf(db, conta)
    usuario.senha_provisoria = False
    db.commit()
    dono, outro = _login_com_o_refresh(client, conta, ANTIGA), _login_com_o_refresh(client, conta, ANTIGA)
    troca = []

    def confere_e_para(**kwargs):
        troca.append(_trocar(client, dono))
        return SimpleNamespace(credential_id=conta.encode(), credential_public_key=b"chave", sign_count=0)

    monkeypatch.setattr(rota_auth.webauthn, "verify_registration_response", confere_e_para)
    desafio = criar_webauthn_pending_token("webauthn_registro", b"desafio", id_usuario=usuario.id_usuario)
    r = client.post("/auth/webauthn/registrar/concluir", json={"desafio_token": desafio, "credencial": {"response": {}}}, headers=outro[0])
    assert (r.status_code, r.json()) == (401, SESSAO_EXPIRADA)
    _segue_com_a_senha_nova(client, db, conta, dono, troca[0])
    assert db.query(CredencialWebAuthn).filter(CredencialWebAuthn.id_usuario == usuario.id_usuario).count() == 0


@pytest.mark.parametrize("rota, corpo, recusa", [
    ("/auth/senha/alterar", {"senha_atual": "SenhaErrada2026", "senha_nova": NOVA}, "Senha atual incorreta."),
    ("/auth/mfa/desativar", {"senha": "SenhaErrada2026", "codigo_totp": "000000"}, "Senha incorreta."),
    ("/auth/mfa/recuperacao/regenerar", {"senha": "SenhaErrada2026"}, "Senha incorreta."),
])
def test_o_erro_da_senha_atual_conta_no_limite_da_entrada(client, db, conta, rota, corpo, recusa):
    usuario = _usuario_do_cpf(db, conta)
    usuario.senha_provisoria = False
    db.commit()
    cabecalho, _ = _login_com_o_refresh(client, conta, ANTIGA)
    usuario = _usuario_do_cpf(db, conta)
    usuario.mfa_secret, usuario.mfa_ativado = pyotp.random_base32(), True
    db.commit()
    for _ in range(MAX_TENTATIVAS_LOGIN):
        r = client.post(rota, json=corpo, headers=cabecalho)
        assert (r.status_code, r.json()["detail"]) == (400, recusa)
    # esgotado o limite, nem a senha certa é conferida, aqui ou na entrada; a sessão aberta segue
    certo = {**corpo, "senha_atual" if "senha_atual" in corpo else "senha": ANTIGA}
    assert client.post(rota, json=certo, headers=cabecalho).status_code == 429
    assert client.post("/auth/login", json={"cpf": conta, "senha": ANTIGA}).status_code == 429
    assert client.get("/auth/me", headers=cabecalho).status_code == 200


def test_acertar_a_senha_atual_devolve_so_a_propria_tentativa_e_a_troca_zera(client, db, conta):
    dono = _login_com_o_refresh(client, conta, ANTIGA)
    for _ in range(2):
        assert _trocar(client, dono, atual="SenhaErrada2026").status_code == 400
    assert _trocar(client, dono, nova=ANTIGA).status_code == 400  # a senha confere; a nova é que não serve
    db.expire_all()
    assert _usuario_do_cpf(db, conta).tentativas_falhas == 2
    assert _trocar(client, dono).status_code == 200
    db.expire_all()
    assert _usuario_do_cpf(db, conta).tentativas_falhas == 0


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="o SQLite escreve uma requisição por vez")
@pytest.mark.parametrize("volta", range(6))
def test_com_fios_de_verdade_nenhuma_sessao_de_antes_sobrevive_a_troca(client, db, conta, volta):
    """Três fios entram e um renova sem parar com a senha de antes, enquanto o dono a troca."""
    dono = _login_com_o_refresh(client, conta, ANTIGA)
    _, refresh_do_outro = _login_com_o_refresh(client, conta, ANTIGA)
    parar, tokens, refreshes, estranhas = threading.Event(), [], [], []

    def entrar():
        cliente = TestClient(app)
        while not parar.is_set():
            r = cliente.post("/auth/login", json={"cpf": conta, "senha": ANTIGA})
            if r.status_code == 200:
                tokens.append(r.json()["access_token"])
                refreshes.append(next(c for c in r.headers.get_list("set-cookie") if c.startswith(REFRESH_COOKIE_NAME)).split(";")[0].split("=", 1)[1])
            elif r.status_code not in (401, 429):
                estranhas.append(r.text)

    def renovar():
        cliente = TestClient(app)
        while not parar.is_set():
            r = cliente.post("/auth/refresh", json={"refresh_token": refresh_do_outro})
            if r.status_code == 200:
                tokens.append(r.json()["access_token"])
            elif r.status_code != 401:
                estranhas.append(r.text)

    fios = [threading.Thread(target=f) for f in (entrar, entrar, entrar, renovar)]
    [f.start() for f in fios]
    time.sleep(1 + 0.137 * volta)
    troca = _trocar(client, dono)
    time.sleep(0.8)
    parar.set()
    [f.join() for f in fios]
    assert tokens and refreshes and not estranhas, estranhas[:3]
    assert [t for t in tokens if client.get("/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code != 401] == []
    assert [t for t in refreshes if client.post("/auth/refresh", json={"refresh_token": t}).status_code != 401] == []
    if troca.status_code == 200:  # os erros dos fios, depois da troca, podem ter chegado ao limite; antes dela, não erram
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {troca.json()['access_token']}"}).status_code == 200
