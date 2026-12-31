"""Senha errada ao entrar (resposta do Presidente, 30/12/2026): quem espera é a ORIGEM das tentativas (o endereço de rede de quem chama), cada vez mais, e não
a conta: ninguém trava a entrada de outra pessoa. Dois limites, que contam os erros das últimas 24 horas da mesma origem:
  - no mesmo CPF: do 5º erro em diante, espera de 15, 30, 60, 120 e, no máximo, 240 minutos, uma a cada novo erro;
  - em qualquer CPF: do 50º em diante, a mesma escada, um degrau a cada 10 erros (quem tenta uma senha em muitas contas).
E um teto por CONTA, bem mais alto, que soma todas as origens: do 30º erro em 24 horas em diante (configuração), a mesma escada, um degrau a cada 3 erros. Ele
não vale para a origem de onde a pessoa já entrou (nos últimos 90 dias), e a troca da senha pelo código do e-mail o zera: ninguém tranca outra pessoa.
O CPF que não existe conta e espera igual: a resposta não diz se ele existe. Guarda-se só uma impressão do CPF, na tabela dos limites por origem.
Os códigos errados do segundo passo NÃO passam por aqui: só chega a eles quem já acertou a senha, e continuam contados na conta
(`app.security.reservar_tentativa`)."""
import hashlib
import hmac
import math
import re
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import security
from app.config_cache import numero
from app.models.associados import Associado
from app.models.core import AuditLog, Usuario
from app.models.protecao_publica import TentativaAcessoPublico as Tentativa

PREFIXO = "login:"
ERROS_NO_CPF, ERROS_DA_ORIGEM, ERROS_POR_DEGRAU_DA_ORIGEM = 5, 50, 10
ESPERA_MINUTOS, ESPERA_MAXIMA_MINUTOS = 15, 240
TETO_DA_CONTA, TETO_PADRAO, TETO_MINIMO, ERROS_POR_DEGRAU_DA_CONTA = "ERROS_DE_SENHA_POR_CONTA_EM_24_HORAS", 30, 10, 3
DIAS_DE_ORIGEM_CONHECIDA = 90


def _rota(cpf: str) -> str:
    security._checar_jwt_secret_configurado()
    digitos = re.sub(r"\D", "", cpf or "")
    return PREFIXO + hmac.new(security.JWT_SECRET.encode(), f"login|{digitos}".encode(), hashlib.sha256).hexdigest()[:32]


def _segundos_de_espera(db: Session, agora: datetime, limite: int, por_degrau: int, *onde) -> int:
    erros, ultimo = db.query(func.count(Tentativa.id_tentativa), func.max(Tentativa.criado_em)).filter(
        Tentativa.criado_em > agora - timedelta(hours=24), *onde,
    ).one()
    if erros < limite:
        return 0
    minutos = min(ESPERA_MINUTOS * 2 ** min((erros - limite) // por_degrau, 10), ESPERA_MAXIMA_MINUTOS)
    return max(0, math.ceil((ultimo + timedelta(minutes=minutos) - agora).total_seconds()))


def _origem_conhecida(db: Session, id_usuario: int | None, ip: str, agora: datetime) -> bool:
    """A pessoa já entrou desta origem?"""
    return id_usuario is not None and db.query(AuditLog.id_log).filter(
        AuditLog.tabela_afetada == "usuarios", AuditLog.id_registro_afetado == id_usuario, AuditLog.acao.in_(("LOGIN", "LOGIN_PASSKEY")),
        AuditLog.ip_origem == ip, AuditLog.timestamp > agora - timedelta(days=DIAS_DE_ORIGEM_CONHECIDA),
    ).first() is not None


def reservar(db: Session, *, cpf: str, ip: str) -> int:
    """Conta a tentativa ANTES de conferir a senha e devolve 0; ou, se a origem ainda tem de esperar, não conta nada e devolve quantos segundos faltam.
    A linha da conta fica travada até gravar: de uma rajada, só as primeiras chegam a ser conferidas."""
    dono = db.query(Associado.id_usuario).filter(Associado.cpf == cpf).scalar()
    if dono is not None:
        db.query(Usuario.id_usuario).filter(Usuario.id_usuario == dono).with_for_update().first()
    agora, rota, da_origem = datetime.utcnow(), _rota(cpf), Tentativa.ip == ip
    espera = max(
        _segundos_de_espera(db, agora, ERROS_NO_CPF, 1, da_origem, Tentativa.rota == rota),
        _segundos_de_espera(db, agora, ERROS_DA_ORIGEM, ERROS_POR_DEGRAU_DA_ORIGEM, da_origem, Tentativa.rota.like(PREFIXO + "%")),
    )
    if not espera:
        da_conta = _segundos_de_espera(db, agora, numero(db, TETO_DA_CONTA, TETO_PADRAO, TETO_MINIMO), ERROS_POR_DEGRAU_DA_CONTA, Tentativa.rota == rota)
        if da_conta and not _origem_conhecida(db, dono, ip, agora):
            espera = da_conta
    if not espera:
        db.add(Tentativa(ip=ip, rota=rota, criado_em=agora))
    db.commit()
    return espera


def esquecer(db: Session, *, cpf: str, ip: str | None = None) -> None:
    """A senha certa zera os erros daquela origem naquele CPF; a troca da senha (sem `ip`), os de todas. Não grava: quem chama decide."""
    consulta = db.query(Tentativa).filter(Tentativa.rota == _rota(cpf))
    if ip is not None:
        consulta = consulta.filter(Tentativa.ip == ip)
    consulta.delete(synchronize_session=False)
