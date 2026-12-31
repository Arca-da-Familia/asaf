"""Resposta do Presidente, 30/12/2026: muitas senhas erradas fazem esperar SÓ a origem das tentativas, cada vez mais, sem travar a conta para quem entra de
outro lugar. A espera é igual para o CPF que existe e o que não existe. O segundo passo (só chega a ele quem sabe a senha) segue contado na conta."""
from datetime import datetime, timedelta

import pytest

from app.models.associados import Associado
from app.models.core import AuditLog, TokenAcesso, Usuario
from app.models.pessoas import Pessoa
from app.models.protecao_publica import TentativaAcessoPublico
from app.services import tentativas_de_entrada as servico
from tests.apoio_mandatos import nova_pessoa
from tests.test_pessoas import _cpf_unico
from tests.test_segunda_pessoa import configurar  # noqa: F401

SENHA = "SenhaForte123456"  # a de `nova_pessoa`
_vez = iter(range(5000))


def _origem() -> str:
    """Uma origem que nenhum outro teste usa."""
    n = next(_vez)
    return f"198.51.{100 + n // 250}.{n % 250 + 1}"


def _conta(db, mfa=False) -> tuple[str, int]:
    associado, cpf = nova_pessoa(db, mfa=mfa)[0], _cpf_unico()
    db.get(Pessoa, associado.id_pessoa).cpf = cpf
    db.commit()
    return cpf, associado.id_usuario


def _entrar(client, cpf, senha="SenhaErrada12345", origem="", inventado="203.0.113.9"):
    # o ingress põe por último o endereço que ele viu; o primeiro é o que o cliente quiser mandar
    return client.post("/auth/login", json={"cpf": cpf, "senha": senha}, headers={"x-forwarded-for": f"{inventado}, {origem}"})


def _passou_o_tempo(db, origem, minutos) -> None:
    for t in db.query(TentativaAcessoPublico).filter(TentativaAcessoPublico.ip == origem).all():
        t.criado_em -= timedelta(minutes=minutos)
    db.commit()


def test_a_espera_e_da_origem_e_a_pessoa_entra_de_outro_lugar(client, db):
    cpf, id_usuario = _conta(db)
    de_fora, de_casa = _origem(), _origem()
    # mudar o endereço que o cliente inventa não o faz parecer outra origem
    assert [_entrar(client, cpf, origem=de_fora, inventado=f"203.0.113.{i}").status_code for i in range(7)] == [401] * 5 + [429] * 2
    recusa = _entrar(client, cpf, SENHA, de_fora)
    assert recusa.status_code == 429 and "15 min" in recusa.json()["detail"] and 0 < int(recusa.headers["retry-after"]) <= 900, "nem com a senha certa"
    assert _entrar(client, cpf, SENHA, de_casa).status_code == 200
    db.expire_all()
    conta = db.get(Usuario, id_usuario)
    assert not conta.tentativas_falhas and conta.bloqueado_ate is None, "a conta não fica travada"
    assert _entrar(client, cpf, SENHA, de_fora).status_code == 429, "a entrada da pessoa não solta a origem das tentativas"


def test_a_espera_cresce_a_cada_erro_ate_4_horas_e_se_esquece_em_24(client, db):
    cpf, _ = _conta(db)
    origem = _origem()
    for _ in range(5):
        assert _entrar(client, cpf, origem=origem).status_code == 401
    for minutos in (15, 30, 60, 120, 240, 240):
        _passou_o_tempo(db, origem, minutos - 1)
        assert _entrar(client, cpf, origem=origem).status_code == 429, minutos
        _passou_o_tempo(db, origem, 1)
        assert _entrar(client, cpf, origem=origem).status_code == 401, minutos
    _passou_o_tempo(db, origem, 24 * 60)
    assert [_entrar(client, cpf, origem=origem).status_code for _ in range(6)] == [401] * 5 + [429]


def test_o_cpf_que_nao_existe_recebe_a_mesma_resposta(client, db):
    (existe, _), nao_existe = _conta(db), _cpf_unico()
    respostas = [[_entrar(client, cpf, origem=origem) for _ in range(6)] for cpf, origem in ((existe, _origem()), (nao_existe, _origem()))]
    assert [(r.status_code, r.json()) for r in respostas[0]] == [(r.status_code, r.json()) for r in respostas[1]]
    assert respostas[0][-1].status_code == 429


def test_acertar_a_senha_zera_os_erros_daquela_origem(client, db):
    cpf, _ = _conta(db)
    origem = _origem()
    for _ in range(3):
        assert [_entrar(client, cpf, origem=origem).status_code for _ in range(4)] == [401] * 4
        assert _entrar(client, cpf, SENHA, origem).status_code == 200


def test_uma_origem_que_erra_em_muitas_contas_tambem_espera(client, db, monkeypatch):
    monkeypatch.setattr(servico, "ERROS_DA_ORIGEM", 6)
    (cpf, _), origem, outra = _conta(db), _origem(), _origem()
    assert [_entrar(client, _cpf_unico(), origem=origem).status_code for _ in range(6)] == [401] * 6
    assert _entrar(client, cpf, SENHA, origem).status_code == 429
    assert _entrar(client, cpf, SENHA, outra).status_code == 200


def _erros_de_muitas_origens(client, cpf, quantos) -> list[int]:
    """`quantos` erros no CPF, cada um de uma origem que nunca apareceu."""
    return [_entrar(client, cpf, origem=_origem()).status_code for _ in range(quantos)]


def test_a_conta_tem_um_teto_bem_mais_alto_somando_todas_as_origens(client, db):
    (cpf, id_usuario), nao_existe = _conta(db), _cpf_unico()
    de_casa = _origem()
    assert _entrar(client, cpf, SENHA, de_casa).status_code == 200
    for alvo in (cpf, nao_existe):  # a resposta não diz se o CPF existe
        assert _erros_de_muitas_origens(client, alvo, 31) == [401] * 30 + [429], alvo
    recusa = _entrar(client, cpf, SENHA, _origem())
    assert recusa.status_code == 429 and "Esqueci a minha senha" in recusa.json()["detail"], recusa.text
    assert recusa.json() == _entrar(client, nao_existe, SENHA, _origem()).json()
    # quem é de fora não tranca a pessoa: do lugar de onde ela já entrou, ela entra, e a conta não é travada
    assert _entrar(client, cpf, SENHA, de_casa).status_code == 200
    db.expire_all()
    assert db.get(Usuario, id_usuario).bloqueado_ate is None
    # a saída, de qualquer lugar: trocar a senha pelo código do e-mail
    servico.esquecer(db, cpf=cpf)
    db.commit()
    assert _entrar(client, cpf, SENHA, _origem()).status_code == 200


def test_o_lugar_conhecido_tambem_espera_pelos_erros_dele(client, db):
    cpf, _ = _conta(db)
    de_casa = _origem()
    assert _entrar(client, cpf, SENHA, de_casa).status_code == 200
    assert [_entrar(client, cpf, origem=de_casa).status_code for _ in range(6)] == [401] * 5 + [429]


def test_a_espera_do_teto_passa_cresce_e_o_teto_e_configuracao(client, db, configurar):  # noqa: F811
    configurar("ERROS_DE_SENHA_POR_CONTA_EM_24_HORAS", 12)
    cpf, _ = _conta(db)
    origens = [_origem() for _ in range(13)]

    def passou(minutos):
        for t in db.query(TentativaAcessoPublico).filter(TentativaAcessoPublico.rota == servico._rota(cpf)).all():
            t.criado_em -= timedelta(minutes=minutos)
        db.commit()

    assert [_entrar(client, cpf, origem=o).status_code for o in origens] == [401] * 12 + [429]
    passou(15)
    assert _erros_de_muitas_origens(client, cpf, 2) == [401, 429]
    passou(15)
    assert _erros_de_muitas_origens(client, cpf, 2) == [401, 429]
    passou(15)
    assert _erros_de_muitas_origens(client, cpf, 1) == [401]
    passou(15)
    assert _erros_de_muitas_origens(client, cpf, 1) == [429], "do 15º erro em diante, a espera dobra"
    passou(15)
    assert _entrar(client, cpf, SENHA, _origem()).status_code == 200
    configurar("ERROS_DE_SENHA_POR_CONTA_EM_24_HORAS", 3)  # abaixo do piso: vale o padrão, 30
    assert _erros_de_muitas_origens(client, _conta(db)[0], 11) == [401] * 11


def test_os_codigos_errados_do_segundo_passo_seguem_contados_na_conta(client, db):
    cpf, id_usuario = _conta(db, mfa=True)
    temporario = _entrar(client, cpf, SENHA, _origem()).json()["login_temp_token"]
    codigos = [client.post("/auth/login/mfa", json={"cpf": cpf, "login_temp_token": temporario, "codigo_recuperacao": "AAAA-BBBB"},
                           headers={"x-forwarded-for": _origem()}).status_code for _ in range(6)]
    assert codigos == [401] * 5 + [429], "mudar de origem não dá códigos a mais"
    db.expire_all()
    assert db.get(Usuario, id_usuario).bloqueado_ate > datetime.utcnow()
    assert _entrar(client, cpf, SENHA, _origem()).status_code == 429


def test_trocar_a_senha_pelo_codigo_do_email_solta_a_propria_origem(db):
    cpf, _ = _conta(db)
    origem = _origem()
    for _ in range(5):
        assert servico.reservar(db, cpf=cpf, ip=origem) == 0
    assert servico.reservar(db, cpf=cpf, ip=origem) > 0
    servico.esquecer(db, cpf=cpf)
    db.commit()
    assert servico.reservar(db, cpf=cpf, ip=origem) == 0


def test_a_auditoria_e_a_sessao_guardam_a_origem_de_verdade_e_o_cpf_nao_fica_no_contador(client, db):
    cpf, id_usuario = _conta(db)
    origem = _origem()
    _entrar(client, cpf, origem=origem)
    falha = db.query(AuditLog).filter(AuditLog.acao == "LOGIN_FALHA", AuditLog.id_registro_afetado == id_usuario).order_by(AuditLog.id_log.desc()).first()
    assert falha.ip_origem == origem
    [tentativa] = db.query(TentativaAcessoPublico).filter(TentativaAcessoPublico.ip == origem).all()
    assert cpf not in tentativa.rota
    assert _entrar(client, cpf, SENHA, origem).status_code == 200
    assert db.query(TokenAcesso).filter(TokenAcesso.id_usuario == id_usuario).one().ip_origem == origem


@pytest.mark.parametrize("dias,fica", [(0, True), (2, False)])
def test_a_limpeza_apaga_as_tentativas_depois_de_um_dia(db, dias, fica):
    from app.services.esqueci_a_senha import limpar_vencidos

    origem = _origem()
    servico.reservar(db, cpf=_cpf_unico(), ip=origem)
    _passou_o_tempo(db, origem, dias * 24 * 60)
    limpar_vencidos(db)
    assert (db.query(TentativaAcessoPublico).filter(TentativaAcessoPublico.ip == origem).count() == 1) is fica
