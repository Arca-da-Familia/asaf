"""Os testes compartilham um só banco, então sobram mandatos vigentes de testes anteriores. Desde a v5.4d cada cargo tem um titular (três
no Conselho Fiscal), então quem precisa dar posse num cargo libera o cargo antes.

v9.6t (decisões do Presidente de 25/11/2026): mandato só se registra e se encerra pelo Presidente ou pelo 1º Secretário em exercício, ninguém
registra o próprio e a Presidência nunca fica vaga. Por isso a ARRUMAÇÃO dos testes (liberar um cargo, dar um cargo a quem o teste precisa) vai
direto ao banco, e só os testes DA regra passam pelas rotas, com `cabecalho_de_quem_registra`. Quem tem cargo já nasce aqui com o segundo passo
cadastrado: o servidor o cobra de toda pessoa com cargo ativo."""
import uuid
from datetime import datetime, timedelta

import pyotp

from app.models.associados import Associado
from app.models.core import NivelAcesso, Usuario
from app.models.mandatos import AGUARDANDO, CANCELADA, Mandato, TrocaDaPresidencia
from app.models.pessoas import Pessoa
from app.security import criar_access_token, hash_senha
from app.services.fuso import hoje_em_belem

DIRETORIA = "DIRETORIA_EXECUTIVA"
CONSELHO = "CONSELHO_FISCAL"
_HASH = hash_senha("SenhaForte123456")  # um só para todas as pessoas: calcular o hash é lento de propósito


def _encerrar(db, vale) -> None:
    agora = datetime.utcnow()
    for mandato in db.query(Mandato).populate_existing().all():
        if mandato.vigente(agora) and vale(mandato):
            mandato.data_fim_efetivo, mandato.motivo_encerramento = agora, "Renúncia"
    db.commit()


def liberar_cargo(client, auth_headers, orgao_codigo, cargo_codigo):
    """Encerra, direto no banco, todo mandato vigente do cargo: a próxima posse não esbarra na regra de vagas."""
    from app.database import SessaoLocal

    with SessaoLocal() as db:
        _encerrar(db, lambda m: (m.orgao_codigo, m.cargo_codigo) == (orgao_codigo, cargo_codigo))


def ninguem_em_exercicio(db) -> None:
    """Nenhum cargo ocupado agora, nem posse marcada para depois, nem troca do Presidente à espera."""
    db.query(TrocaDaPresidencia).filter(TrocaDaPresidencia.situacao == AGUARDANDO).update({"situacao": CANCELADA})
    _encerrar(db, lambda _m: True)
    agora = datetime.utcnow()
    db.query(Mandato).filter(Mandato.data_inicio > agora, Mandato.data_fim_efetivo.is_(None)).update({"data_fim_efetivo": agora})
    db.commit()
    db.expire_all()


def primeira_carga_de_novo(db) -> None:
    """O sistema novo: além de ninguém em exercício, nenhum Presidente ou Secretário que já tenha estado (o registro deles vira histórico antigo)."""
    ninguem_em_exercicio(db)
    for mandato in db.query(Mandato).filter(Mandato.orgao_codigo == DIRETORIA, Mandato.cargo_codigo.in_(("PRESIDENTE", "SECRETARIO", "VICE_SECRETARIO"))):
        if mandato.data_inicio <= datetime.utcnow():
            mandato.criado_em = max(mandato.data_fim_previsto + timedelta(days=2), mandato.criado_em)  # registrado depois do último dia
            if mandato.data_fim_efetivo and mandato.data_fim_efetivo > _ha(1):  # o de longa data não ocupa os anos em que o teste cadastra histórico
                mandato.data_inicio = max(mandato.data_inicio, _ha(1))
    db.commit()


def nova_pessoa(db, nome="Dirigente", com_login=True, mfa=True, nivel="Associado") -> tuple[Associado, dict]:
    """Um associado de nível comum (o poder vem do cargo) e o cabeçalho do login dele."""
    marca = uuid.uuid4().hex[:10]
    pessoa = Pessoa(nome_completo=f"{nome} {marca}")
    db.add(pessoa)
    db.flush()
    associado, cabecalho = Associado(id_pessoa=pessoa.id_pessoa), {}
    if com_login:
        id_nivel = db.query(NivelAcesso.id_nivel).filter(NivelAcesso.nome_nivel == nivel).scalar()
        usuario = Usuario(
            email=f"cargo.{marca}@teste.local", senha_hash=_HASH, id_nivel=id_nivel, ativo=True,
            mfa_ativado=mfa, mfa_secret=pyotp.random_base32() if mfa else None,
        )
        db.add(usuario)
        db.flush()
        associado.id_usuario = usuario.id_usuario
        cabecalho = {"Authorization": f"Bearer {criar_access_token(usuario)}"}
    db.add(associado)
    db.commit()
    return associado, cabecalho


def com_segundo_passo(db, id_associado) -> None:
    """A conta da pessoa, se houver, com o aplicativo autenticador já cadastrado: quem tem cargo só opera assim."""
    id_usuario = db.query(Associado.id_usuario).filter(Associado.id_associado == id_associado).scalar()
    usuario = db.get(Usuario, id_usuario) if id_usuario else None
    if usuario and not usuario.mfa_ativado:
        usuario.mfa_ativado, usuario.mfa_secret = True, pyotp.random_base32()
        db.commit()


def dar_posse_direto(db, id_associado, cargo, orgao=None, inicio=None, fim=None) -> int:
    """A posse direto no banco (a arrumação de um teste que não é sobre a posse), de 4 anos se não se disser o fim, com `com_segundo_passo`."""
    comeco = datetime.combine(inicio or hoje_em_belem() - timedelta(days=1), datetime.min.time())
    mandato = Mandato(
        id_associado=id_associado, orgao_codigo=orgao or (CONSELHO if cargo == CONSELHO else DIRETORIA), cargo_codigo=cargo, data_inicio=comeco,
        data_fim_previsto=datetime.combine(fim, datetime.min.time()) if fim else comeco.replace(year=comeco.year + 4),
    )
    db.add(mandato)
    db.commit()
    com_segundo_passo(db, id_associado)
    return mandato.id_mandato


def de_longa_data(db, id_mandato, dias=400, acesso=None) -> None:
    """Quem está no cargo e tem acesso ao sistema há `dias` (o acesso, há `acesso`), como a segunda pessoa da troca do Presidente precisa estar."""
    mandato = db.get(Mandato, id_mandato)
    mandato.data_inicio, mandato.criado_em = min(mandato.data_inicio, _ha(dias)), _ha(dias)
    id_usuario = db.query(Associado.id_usuario).filter(Associado.id_associado == mandato.id_associado).scalar()
    if id_usuario:
        db.get(Usuario, id_usuario).data_criacao = _ha(dias if acesso is None else acesso)
    db.commit()


def _ha(dias) -> datetime:
    return datetime.utcnow() - timedelta(days=dias)


def segunda_pessoa(db) -> dict:
    """O login de quem confirma a troca do Presidente (resposta do Presidente, 30/12/2026): outra pessoa da Diretoria, aqui o 2º Tesoureiro."""
    _encerrar(db, lambda m: (m.orgao_codigo, m.cargo_codigo) == (DIRETORIA, "VICE_TESOUREIRO"))
    associado, cabecalho = nova_pessoa(db, nome="Segunda Pessoa")
    de_longa_data(db, dar_posse_direto(db, associado.id_associado, "VICE_TESOUREIRO"))
    return cabecalho


def confirmar_a_troca(client, cabecalho, pedido=None):
    """A troca do Presidente que está à espera (a de `pedido`, se vier a resposta dele), confirmada por quem tem este login."""
    assert pedido is None or pedido.status_code == 200, pedido.text
    troca = client.get("/api/mandatos/troca-da-presidencia", headers=cabecalho).json()["troca"]
    return client.post(f"/api/mandatos/troca-da-presidencia/{troca['id_troca']}/confirmar", headers=cabecalho, json={"senha": "SenhaForte123456"})


def cabecalho_de_quem_registra(db, cargo_em_teste="") -> dict:
    """O login de quem pode registrar mandatos: o 1º Secretário ou, quando o cargo em teste é o dele, o Presidente (posse nova, direto no banco)."""
    cargo = "PRESIDENTE" if cargo_em_teste == "SECRETARIO" else "SECRETARIO"
    _encerrar(db, lambda m: (m.orgao_codigo, m.cargo_codigo) == (DIRETORIA, cargo))
    associado, cabecalho = nova_pessoa(db, nome="Quem Registra")
    dar_posse_direto(db, associado.id_associado, cargo)
    return cabecalho
