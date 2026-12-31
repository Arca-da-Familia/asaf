"""Quem os testes das regras de dinheiro e de eventos precisam ter à mão: uma pessoa com o login dela e, quando a regra fala de cargo, a posse direto no banco (estes testes não são
sobre a posse). Dados inventados."""
import uuid
from datetime import date, datetime, timedelta

import pyotp

from app.database import SessaoLocal
from app.models.associados import Associado
from app.models.core import NivelAcesso, Usuario
from app.models.mandatos import Mandato
from app.models.pessoas import Pessoa
from app.security import criar_access_token, hash_senha

DIRETORIA = "DIRETORIA_EXECUTIVA"
_HASH = hash_senha("SenhaForte123456")  # um só para todas: calcular o hash é lento de propósito


def nova_pessoa(db, nome="Dirigente", com_login=True, nivel="Associado") -> tuple[Associado, dict]:
    """Um associado e o cabeçalho do login dele, com o segundo passo já cadastrado."""
    marca = uuid.uuid4().hex[:10]
    pessoa = Pessoa(nome_completo=f"{nome} {marca}")
    db.add(pessoa)
    db.flush()
    associado, cabecalho = Associado(id_pessoa=pessoa.id_pessoa), {}
    if com_login:
        id_nivel = db.query(NivelAcesso.id_nivel).filter(NivelAcesso.nome_nivel == nivel).scalar()
        usuario = Usuario(email=f"pessoa.{marca}@teste.local", senha_hash=_HASH, id_nivel=id_nivel, ativo=True, mfa_ativado=True, mfa_secret=pyotp.random_base32())
        db.add(usuario)
        db.flush()
        associado.id_usuario = usuario.id_usuario
        cabecalho = {"Authorization": f"Bearer {criar_access_token(usuario)}"}
    db.add(associado)
    db.commit()
    return associado, cabecalho


def liberar_cargo(cargo) -> None:
    """Encerra o mandato vigente do cargo na Diretoria: a próxima posse não esbarra na regra de vagas."""
    agora = datetime.utcnow()
    with SessaoLocal() as db:
        for mandato in db.query(Mandato).filter(Mandato.orgao_codigo == DIRETORIA, Mandato.cargo_codigo == cargo).all():
            if mandato.vigente(agora):
                mandato.data_fim_efetivo, mandato.motivo_encerramento = agora, "Renúncia"
        db.commit()


def dar_posse_direto(db, id_associado, cargo) -> None:
    comeco = datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    db.add(Mandato(id_associado=id_associado, orgao_codigo=DIRETORIA, cargo_codigo=cargo, data_inicio=comeco, data_fim_previsto=comeco + timedelta(days=4 * 365)))
    db.commit()
