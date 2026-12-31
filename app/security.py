"""Autenticação (senha, JWT) e autorização (permissão por nível) - v0.1 do plano.

Fica separado de app/utils.py (que é só formatação/HTML) porque isso é código de
segurança - merece estar isolado e fácil de auditar sozinho.
"""
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
import pyotp
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import case, func, or_, text, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.core import NivelAcesso, PermissaoSistema, TokenAcesso, Usuario, CodigoRecuperacaoMFA, perfil_permissao

# JWT_SECRET vem do ambiente (Key Vault -> Container App em produção), igual DATABASE_URL.
# Nunca hardcoded - se não estiver configurado, falha alto (nunca assina token com segredo
# adivinhável).
JWT_SECRET = os.environ.get("JWT_SECRET")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTOS = 45
REFRESH_TOKEN_DIAS = 30
MAX_TENTATIVAS_LOGIN = 5
BLOQUEIO_MINUTOS = 15

# Cookie do refresh token (v0.2.1a): HttpOnly + SameSite=Strict + Secure (em produção).
# Secure pode ser desligado via COOKIE_SECURE=false apenas para dev local via HTTP (localhost) —
# um cookie Secure não é gravado pelo navegador em conexão HTTP sem TLS.
REFRESH_COOKIE_NAME = "asaf_refresh"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "true").lower() != "false"

# v0.4 - Passkey (WebAuthn). RP_ID precisa ser o domínio exato (ou domínio-pai registrável)
# de onde o navegador chama navigator.credentials.create()/get() - aqui é o painel React,
# nunca a API (CORS_ORIGINS acima confirma que painel e API já são origens separadas em
# produção). ORIGIN é a origem completa (com esquema) que o navegador manda em
# clientDataJSON - tem que bater exatamente, senão a verificação recusa.
WEBAUTHN_RP_ID = os.environ.get("WEBAUTHN_RP_ID", "localhost")
WEBAUTHN_RP_NAME = os.environ.get("WEBAUTHN_RP_NAME", "ASAF")
WEBAUTHN_ORIGIN = os.environ.get("WEBAUTHN_ORIGIN", "http://localhost:5173")

_bearer_scheme = HTTPBearer(auto_error=False)


def _checar_jwt_secret_configurado():
    if not JWT_SECRET:
        # Erro de configuração do ambiente, não do usuário - 500, não 401.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET não configurado no ambiente do servidor.",
        )


# ==========================================
# SENHA (bcrypt - nunca hash rápido tipo sha256/md5)
# ==========================================
def hash_senha(senha_pura: str) -> str:
    return bcrypt.hashpw(senha_pura.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_senha(senha_pura: str, hash_armazenado: str) -> bool:
    try:
        return bcrypt.checkpw(senha_pura.encode("utf-8"), hash_armazenado.encode("utf-8"))
    except ValueError:
        # hash_armazenado em formato inválido/antigo (ex.: sha256 legado) - trata como senha errada,
        # nunca deixa passar.
        return False


# ==========================================
# CÓDIGOS DE RECUPERAÇÃO DE MFA (v0.2.2d)
# ==========================================
def _normalizar_codigo_recuperacao(codigo: str) -> str:
    """Aceita o código com ou sem hífens/espaços e em qualquer caixa."""
    return "".join(ch for ch in codigo.upper() if ch.isalnum())


def gerar_codigos_recuperacao(db: Session, usuario: Usuario, quantidade: int = 10) -> list[str]:
    """Gera N códigos de uso único, grava apenas o hash bcrypt de cada um e devolve os valores
    em texto puro UMA única vez (quem chama é responsável por exibi-los e nunca mais guardá-los)."""
    revogar_codigos_recuperacao(db, usuario)
    codigos = ["-".join(secrets.token_hex(2).upper() for _ in range(3)) for _ in range(quantidade)]
    for codigo in codigos:
        db.add(CodigoRecuperacaoMFA(
            id_usuario=usuario.id_usuario,
            codigo_hash=hash_senha(_normalizar_codigo_recuperacao(codigo)),
        ))
    db.commit()
    return codigos


def verificar_codigo_recuperacao(db: Session, usuario: Usuario, codigo_informado: str) -> bool:
    """Confere o código contra os hashes pendentes do usuário e, se bater, queima (marca usado)."""
    normalizado = _normalizar_codigo_recuperacao(codigo_informado)
    if not normalizado:
        return False
    pendentes = (
        db.query(CodigoRecuperacaoMFA)
        .filter(CodigoRecuperacaoMFA.id_usuario == usuario.id_usuario, CodigoRecuperacaoMFA.usado == False)
        .all()
    )
    for registro in pendentes:
        if verificar_senha(normalizado, registro.codigo_hash):
            registro.usado = True
            db.commit()
            return True
    return False


def revogar_codigos_recuperacao(db: Session, usuario: Usuario):
    """Apaga todos os códigos de recuperação do usuário (reset de MFA e regeração)."""
    db.query(CodigoRecuperacaoMFA).filter(CodigoRecuperacaoMFA.id_usuario == usuario.id_usuario).delete()
    db.commit()


# Lista das senhas mais comuns (v0.2.5) — verificada na troca de senha. A política é
# "mínimo 8 caracteres + não estar nesta lista" (reduzido de 10 pra 8 em 2026-09-15, decisão do
# usuário: 10 é difícil demais de lembrar pra associado comum, e a lista de comuns já cobre o
# risco real - nunca regra decorativa de "1 maiúscula e 1 símbolo" (que só gera `Senha@123`).
# Lista derivada de vazamentos públicos conhecidos.
SENHAS_COMUNS = frozenset({
    "123456", "123456789", "12345678", "1234567", "1234567890", "password", "password1",
    "password123", "12345678910", "12345678901", "qwerty", "qwerty123", "abc123", "123123",
    "111111", "11111111", "222222", "333333", "444444", "555555", "666666", "777777",
    "888888", "999999", "000000", "senha", "senha123", "senha1234", "senha12345", "senha1",
    "senha12", "senha@123", "senha@1234", "admin", "admin123", "administrador", "admin12345",
    "123mudar", "mudar123", "brasil", "brasil123", "futebol", "futebol10", "flamengo",
    "palmeiras", "corinthians", "santos", "vasco", "gremio", "123456a", "1q2w3e4r", "1q2w3e",
    "iloveyou", "dragon", "monkey", "letmein", "master", "welcome", "login", "princess",
    "sunshine", "superman", "batman", "starwars", "passw0rd", "p@ssw0rd", "teste", "teste123",
    "asdfgh", "asdfghjkl", "zxcvbnm", "qazwsx", "654321", "147258", "147258369", "2580",
    "112233", "121212", "131313", "159753", "012345", "102030", "a1b2c3", "abcde", "abcdef",
    "password!", "s3nh4", "101010", "22222222", "99999999", "1234qwer", "123qwe", "qwe123",
    "associacao", "arcada", "familia", "familia123", "jesus", "jesuscristo", "deusefiel",
    "amor123", "felicidade", "aleatorio", "temp123", "novasenha", "minhasenha", "eusou",
})


def validar_senha_forte(senha: str) -> Optional[str]:
    """Retorna uma mensagem de erro se a senha não atende à política, ou None se é aceitável."""
    if len(senha) < 8:
        return "A senha deve ter pelo menos 8 caracteres."
    # o bcrypt só aceita até 72 bytes (achado da conferência do "Esqueci a minha senha": passar disso dava erro 500 em vez de uma recusa)
    if len(senha.encode("utf-8")) > 72:
        return "A senha é longa demais: use no máximo 72 caracteres (letras com acento contam como dois)."
    if senha.lower() in SENHAS_COMUNS:
        return "Essa senha é muito comum e fácil de adivinhar. Escolha outra."
    return None


# ==========================================
# BLOQUEIO POR FORÇA BRUTA (guardado no banco, não em memória do processo -
# funciona igual mesmo com várias réplicas do Container App)
# ==========================================
def reservar_tentativa(db: Session, usuario: Usuario) -> bool:
    """v9.6t (achado I4 da revisão de portão da v9.6s): conta a tentativa ANTES de conferir a senha, o código ou a passkey, com a soma e a
    condição no próprio banco. De muitas requisições ao mesmo tempo, só as `MAX_TENTATIVAS_LOGIN` primeiras chegam a ser conferidas; as outras
    recebem False (conta bloqueada). O acerto completo zera (ao gravar a sessão); a senha certa com o segundo passo ainda por fazer
    devolve só a sua (`devolver_tentativa`); o erro não precisa de mais nada: já está contado."""
    agora = datetime.utcnow()
    contadas = func.coalesce(Usuario.tentativas_falhas, 0) + 1
    reservou = db.execute(
        update(Usuario)
        .where(Usuario.id_usuario == usuario.id_usuario, or_(Usuario.bloqueado_ate.is_(None), Usuario.bloqueado_ate <= agora))
        .values(
            tentativas_falhas=contadas,
            bloqueado_ate=case((contadas >= MAX_TENTATIVAS_LOGIN, agora + timedelta(minutes=BLOQUEIO_MINUTOS)), else_=None),
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    db.refresh(usuario)
    return reservou == 1


def devolver_tentativa(db: Session, usuario: Usuario) -> None:
    """Desfaz a reserva desta requisição (e o bloqueio que ela causou). Os erros contados antes, e os de outra requisição, continuam contados."""
    db.execute(
        update(Usuario)
        .where(Usuario.id_usuario == usuario.id_usuario, Usuario.tentativas_falhas > 0)
        .values(tentativas_falhas=Usuario.tentativas_falhas - 1, bloqueado_ate=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(usuario)


# Zera os erros contados e o bloqueio: o acerto completo (entrar, trocar a senha).
SEM_ERROS = {"tentativas_falhas": 0, "bloqueado_ate": None}


# ==========================================
# A SESSÃO É DA SENHA COM QUE SE ENTROU - v9.6t
# A troca da senha encerra as sessões da conta (`encerrar_as_sessoes_de_antes_da_troca_da_senha`), inclusive a que está sendo aberta ou renovada no
# mesmo instante. Quem abre ou renova lê a versão das sessões ANTES de conferir a credencial e grava a sessão com a linha do usuário travada, na
# mesma transação em que reconfere a versão; o access token leva a versão lida, nunca a de depois.
# ==========================================
def travar_se_a_senha_nao_mudou(db: Session, usuario: Usuario, versao: int, **valores) -> bool:
    """Trava a linha do usuário até o fim da transação (um UPDATE: vale no Postgres e no SQLite) e grava `valores` nela. False: a senha mudou
    depois que `versao` foi lida; quem chama recusa."""
    return db.execute(
        update(Usuario)
        .where(Usuario.id_usuario == usuario.id_usuario, func.coalesce(Usuario.versao_da_sessao, 0) == versao)
        .values(versao_da_sessao=versao, **valores)
        .execution_options(synchronize_session=False)
    ).rowcount == 1


# ==========================================
# CÓDIGO DO APLICATIVO AUTENTICADOR (TOTP) DE USO ÚNICO - v9.6s (achado A2 da revisão de 23/11/2026)
# O mesmo código de 6 dígitos valia duas vezes na mesma janela: quem o via (ou interceptava) entrava de novo. Guarda-se o número da janela de
# 30 s do último código aceito por usuário e só se aceita janela MAIOR (RFC 6238, seção 5.2). A tolerância de relógio continua de uma janela
# para cada lado, como antes.
# ==========================================
def _instante_atual() -> float:
    """O relógio dos códigos (os testes o fixam para não depender da virada da janela de 30 s)."""
    return time.time()


def passo_totp_aceito(segredo: str, codigo: Optional[str], ultimo_passo: Optional[int]) -> Optional[int]:
    """Devolve a janela em que o código bate (a atual, a anterior ou a seguinte) e que seja MAIOR que a última aceita; senão, None."""
    if not segredo or not codigo:
        return None
    totp = pyotp.TOTP(segredo)
    atual = int(_instante_atual()) // totp.interval
    for passo in (atual - 1, atual, atual + 1):
        if ultimo_passo is not None and passo <= ultimo_passo:
            continue
        if pyotp.utils.strings_equal(str(codigo), totp.generate_otp(passo)):
            return passo
    return None


def registrar_passo_totp(db: Session, usuario: Usuario, passo: int) -> bool:
    """Grava a janela aceita com uma condição no próprio banco (só se for maior que a gravada): de duas requisições ao mesmo tempo com o
    mesmo código, só a primeira grava; a outra recebe False e é recusada."""
    gravou = db.execute(
        update(Usuario)
        .where(
            Usuario.id_usuario == usuario.id_usuario,
            or_(Usuario.mfa_ultimo_passo_totp.is_(None), Usuario.mfa_ultimo_passo_totp < passo),
        )
        .values(mfa_ultimo_passo_totp=passo)
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    db.refresh(usuario)
    return gravou == 1


# ==========================================
# JWT (access token stateless + refresh token opaco guardado em TokenAcesso)
# ==========================================
def criar_access_token(usuario: Usuario, id_nivel_impersonado: Optional[int] = None, versao_da_sessao: Optional[int] = None) -> str:
    """`versao_da_sessao`: a que foi lida junto com a credencial (v9.6t); sem ela, a do objeto. `id_nivel_impersonado` só é usado pelo modo "ver como" (v0.2.9, POST /auth/impersonar):
    o token continua identificando o USUÁRIO real (id_usuario), só a checagem de permissão passa
    a olhar para este nível em vez do nível real — nunca o contrário, nunca eleva privilégio."""
    _checar_jwt_secret_configurado()
    agora = datetime.now(timezone.utc)
    payload = {
        "id_usuario": usuario.id_usuario,
        "id_nivel": usuario.id_nivel,
        # v9.6s (I1): a versão das sessões da conta; a troca da senha a faz subir e o token de versão anterior deixa de valer
        "versao_da_sessao": (usuario.versao_da_sessao or 0) if versao_da_sessao is None else versao_da_sessao,
        "iat": agora,
        "exp": agora + timedelta(minutes=ACCESS_TOKEN_MINUTOS),
        "type": "access",
    }
    if id_nivel_impersonado is not None:
        payload["id_nivel_impersonado"] = id_nivel_impersonado
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def criar_mfa_pending_token(usuario: Usuario, versao_da_sessao: int) -> str:
    """Token de vida curta (5 min) emitido no 1º passo do login quando MFA está ativado -
    permite o 2º passo (/auth/login/mfa) sem reenviar a senha, sem liberar acesso real. Leva a versão das sessões lida com a senha (v9.6t): se ela
    mudar entre os dois passos, o 2º é recusado."""
    _checar_jwt_secret_configurado()
    agora = datetime.now(timezone.utc)
    payload = {
        "id_usuario": usuario.id_usuario,
        "versao_da_sessao": versao_da_sessao,
        "iat": agora,
        "exp": agora + timedelta(minutes=5),
        "type": "mfa_pending",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decodificar_mfa_pending_token(token: str) -> dict:
    _checar_jwt_secret_configurado()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de MFA inválido ou expirado.")
    if payload.get("type") != "mfa_pending":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de MFA inválido.")
    return payload


def criar_webauthn_pending_token(tipo: str, challenge: bytes, id_usuario: Optional[int] = None) -> str:
    """v0.4 - carrega o desafio (challenge) do WebAuthn entre 'iniciar' e 'concluir' sem precisar
    de tabela/estado em memória (mesmo raciocínio de `criar_mfa_pending_token`: stateless, funciona
    igual com várias réplicas do Container App). `tipo` é "webauthn_registro" ou "webauthn_login" -
    login usernameless não tem `id_usuario` ainda neste ponto (só é descoberto depois, pela
    credencial que o navegador devolver)."""
    _checar_jwt_secret_configurado()
    agora = datetime.now(timezone.utc)
    payload = {
        "challenge": challenge.hex(),
        "iat": agora,
        "exp": agora + timedelta(minutes=5),
        "type": tipo,
    }
    if id_usuario is not None:
        payload["id_usuario"] = id_usuario
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decodificar_webauthn_pending_token(token: str, tipo_esperado: str) -> dict:
    _checar_jwt_secret_configurado()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Desafio de passkey inválido ou expirado.")
    if payload.get("type") != tipo_esperado:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Desafio de passkey inválido.")
    payload["challenge"] = bytes.fromhex(payload["challenge"])
    return payload


def criar_token_carteirinha(id_pessoa: int, dias_validade: int = 365) -> str:
    """v1.1 - carteirinha digital: token curto, verificável sem autenticação
    (/carteirinha/verificar/{token}), que carrega só `id_pessoa` + validade - nunca CPF,
    telefone ou endereço (o endpoint de verificação também nunca devolve esses dados; ver
    DECISOES_CONGELADAS sobre dado sensível não vazar em endpoint público)."""
    _checar_jwt_secret_configurado()
    agora = datetime.now(timezone.utc)
    payload = {
        "id_pessoa": id_pessoa,
        "iat": agora,
        "exp": agora + timedelta(days=dias_validade),
        "type": "carteirinha",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decodificar_token_carteirinha(token: str) -> dict:
    _checar_jwt_secret_configurado()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Carteirinha inválida ou expirada.")
    if payload.get("type") != "carteirinha":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Carteirinha inválida.")
    return payload


def criar_token_portaria(id_token_portaria: int, id_evento: int, horas_validade: int = 48) -> str:
    """v4.8 - token de operação da portaria: dá acesso aos endpoints de check-in/check-out de UM
    evento, sem login de quem opera. Carrega só o id da linha `TokenPortaria` (não `id_evento`
    sozinho) porque a revogação de verdade é checada contra aquela linha
    (`app/services/portaria.py::verificar_token_portaria`) - o JWT aqui só prova "este dispositivo
    tem um token válido", nunca substitui a consulta ao banco antes de aceitar uma ação."""
    _checar_jwt_secret_configurado()
    agora = datetime.now(timezone.utc)
    payload = {
        "id_token_portaria": id_token_portaria,
        "id_evento": id_evento,
        "iat": agora,
        "exp": agora + timedelta(hours=horas_validade),
        "type": "portaria",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decodificar_token_portaria(token: str) -> dict:
    _checar_jwt_secret_configurado()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de portaria inválido ou expirado.")
    if payload.get("type") != "portaria":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token de portaria inválido.")
    return payload


def criar_refresh_token(
    db: Session,
    usuario: Usuario,
    ip_origem: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> str:
    token = secrets.token_urlsafe(48)
    db.add(
        TokenAcesso(
            id_usuario=usuario.id_usuario,
            token=token,
            data_expiracao=datetime.utcnow() + timedelta(days=REFRESH_TOKEN_DIAS),
            ip_origem=ip_origem,
            user_agent=user_agent,
            criado_em=datetime.utcnow(),
        )
    )
    db.commit()
    return token


def validar_refresh_token(db: Session, token: str) -> tuple[Usuario, int]:
    """O dono da sessão e a versão das sessões que o novo access token leva (v9.6t: lida com a linha do usuário travada, a mesma que a troca da
    senha trava antes de apagar as sessões; se esta caiu, a renovação é recusada)."""
    registro = db.query(TokenAcesso).filter(TokenAcesso.token == token).first()
    if registro is None or registro.data_expiracao < datetime.utcnow():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token inválido ou expirado.")
    db.execute(
        update(Usuario).where(Usuario.id_usuario == registro.id_usuario).values(versao_da_sessao=Usuario.versao_da_sessao)
        .execution_options(synchronize_session=False)
    )
    usuario = db.query(Usuario).filter(Usuario.id_usuario == registro.id_usuario).populate_existing().first()
    if usuario is None or not usuario.ativo:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário inválido ou inativo.")
    versao = usuario.versao_da_sessao or 0
    # v0.2.5 - registra o último uso (aparece na tela de Sessões ativas).
    usou = db.query(TokenAcesso).filter(TokenAcesso.token == token).update({"ultimo_uso_em": datetime.utcnow()}, synchronize_session=False)
    if usou != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token inválido ou expirado.")
    db.commit()
    return usuario, versao


def revogar_refresh_token(db: Session, token: str):
    db.query(TokenAcesso).filter(TokenAcesso.token == token).delete()
    db.commit()


def encerrar_as_sessoes_de_antes_da_troca_da_senha(db: Session, usuario: Usuario, refresh_que_fica: Optional[str] = None) -> int:
    """A senha da conta mudou: TODO access token emitido antes deixa de valer (a versão das sessões sobe; achado I1 da revisão de portão da
    v9.6s) e os refresh tokens são apagados, menos o da sessão de quem trocou (`refresh_que_fica`, o cookie dela), que segue renovando com
    a versão nova. Não grava: entra na MESMA transação da senha nova, para nenhum refresh, entre uma coisa e outra, emitir um token da
    versão nova a uma sessão que ia cair. Devolve a versão nova."""
    usuario.versao_da_sessao = Usuario.versao_da_sessao + 1  # no próprio banco: duas trocas ao mesmo tempo sobem as duas
    # v9.6t: a versão sobe (e trava a linha do usuário) ANTES de apagar as sessões: a que estava sendo aberta já foi gravada, e cai aqui, ou vai
    # encontrar a versão nova, e é recusada
    db.flush()
    versao_nova = usuario.versao_da_sessao
    refresh = db.query(TokenAcesso).filter(TokenAcesso.id_usuario == usuario.id_usuario)
    if refresh_que_fica:
        refresh = refresh.filter(TokenAcesso.token != refresh_que_fica)
    refresh.delete(synchronize_session=False)
    return versao_nova


def decodificar_access_token(token: str) -> dict:
    _checar_jwt_secret_configurado()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão expirada.")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido.")
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token inválido.")
    return payload


def decodificar_access_token_silencioso(token: str) -> Optional[dict]:
    """Variante de decodificar_access_token que nunca lança - usada pelo middleware que
    bloqueia escrita em modo impersonação (v0.2.9), que não deve interferir no fluxo normal
    de autenticação/erro de uma rota (isso é responsabilidade de get_current_user)."""
    if not JWT_SECRET:
        return None
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        return None
    return payload if payload.get("type") == "access" else None


def _usuario_do_token(credenciais: Optional[HTTPAuthorizationCredentials], db: Session) -> Usuario:
    if credenciais is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Não autenticado.")
    payload = decodificar_access_token(credenciais.credentials)
    usuario = db.query(Usuario).filter(Usuario.id_usuario == payload["id_usuario"]).first()
    if usuario is None or not usuario.ativo:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuário inválido ou inativo.")
    # v9.6s (I1) - a senha mudou depois deste token: ele deixou de valer (o mesmo 401 do token vencido; o painel renova pelo cookie da sessão
    # de quem trocou, que ficou). Token sem a versão (emitido antes da v9.6s) vale como a primeira.
    if payload.get("versao_da_sessao", 0) != (usuario.versao_da_sessao or 0):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão expirada.")
    # v0.2.9 - atributo só em memória (nunca persistido): se o token carrega o claim do modo
    # "ver como", toda checagem de permissão desta requisição usa este nível, não o real.
    usuario.id_nivel_impersonado = payload.get("id_nivel_impersonado")
    return usuario


# ==========================================
# PENDÊNCIAS DA CONTA, COBRADAS NO SERVIDOR - v9.6s (achados A3 e A4 da revisão de 23/11/2026)
# A troca da senha provisória e o segundo passo obrigatório do nível eram cobrados só pela TELA (o painel leva às telas de troca e de cadastro):
# pela API, a conta com a senha que a secretaria conhece, e a de nível Presidente sem o segundo passo, faziam tudo. Agora TODA rota com login
# passa por este portão (`get_current_user`, e por ele `exigir_permissao`). Na mesma ordem do painel:
#   1. senha provisória: só `/auth/me` e a troca da senha (ninguém cadastra o segundo passo com uma senha que outra pessoa conhece);
#   2. segundo passo obrigatório (do nível ou, desde a v9.6t, do cargo) ainda não cadastrado: só `/auth/me` e o cadastro dele (`/auth/mfa/ativar` e `/auth/mfa/confirmar`).
# O resto recebe a MESMA recusa 403, antes de qualquer consulta da rota (igual para o registro que existe e o que não existe). Sair
# (`/auth/logout`) não depende de login. A exigência do segundo passo é a do nível REAL (o "ver como" não a tira), como no `/auth/me`.
# ==========================================
RECUSA_SENHA_PROVISORIA = "A sua senha ainda é a provisória, que outra pessoa definiu. Troque a senha para continuar."
RECUSA_SEGUNDO_PASSO_PENDENTE = "O seu nível de acesso ou o seu cargo exige a verificação em duas etapas. Cadastre o aplicativo autenticador para continuar."


# v9.6t (decisão do Presidente, 25/11/2026): o segundo passo é obrigatório para TODA pessoa com cargo ativo, "vinculado ao cargo da pessoa". A única
# dispensa é a decisão dele de 05/10/2026: na homologação entra-se só com CPF e senha. O nome do banco é perguntado ao próprio Postgres; nenhuma tela,
# catálogo ou variável de ambiente afrouxa a produção.
BANCO_DE_HOMOLOGACAO = "asaf_hml"


def _nome_do_banco(db: Session) -> Optional[str]:
    return db.execute(text("SELECT current_database()")).scalar() if db.get_bind().dialect.name == "postgresql" else None


def _tem_cargo_ativo(db: Session, usuario: Usuario) -> bool:
    from app.models.associados import Associado
    from app.services.mandatos import mandatos_vigentes_do_associado

    associado = db.query(Associado).filter(Associado.id_usuario == usuario.id_usuario).first()
    return associado is not None and bool(mandatos_vigentes_do_associado(db, associado.id_associado))


def segundo_passo_obrigatorio(db: Session, usuario: Usuario) -> bool:
    """O nível REAL da conta, ou um cargo em mandato vigente, exige o segundo passo (MFA)? Mesma regra do `mfa_obrigatorio` do `/auth/me`."""
    nivel = db.query(NivelAcesso).filter(NivelAcesso.id_nivel == usuario.id_nivel).first()
    if nivel is not None and nivel.exige_mfa:
        return True
    return _tem_cargo_ativo(db, usuario) and _nome_do_banco(db) != BANCO_DE_HOMOLOGACAO


def segundo_passo_pendente(db: Session, usuario: Usuario) -> bool:
    return not usuario.mfa_ativado and segundo_passo_obrigatorio(db, usuario)


def _barrar_pendencias(db: Session, usuario: Usuario, libera_senha_provisoria: bool = False, libera_segundo_passo: bool = False) -> None:
    if usuario.senha_provisoria:
        if libera_senha_provisoria:
            return  # a senha vem primeiro; o segundo passo é cobrado depois que ela for trocada
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RECUSA_SENHA_PROVISORIA)
    if not libera_segundo_passo and segundo_passo_pendente(db, usuario):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RECUSA_SEGUNDO_PASSO_PENDENTE)


def get_current_user(
    credenciais: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Usuario:
    """O usuário logado SEM pendência na conta: é o que toda rota com login usa (direto ou por `exigir_permissao`)."""
    usuario = _usuario_do_token(credenciais, db)
    _barrar_pendencias(db, usuario)
    return usuario


def usuario_mesmo_com_pendencias(
    credenciais: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Usuario:
    """Só para `/auth/me`: o painel precisa saber da pendência para levar a pessoa à tela certa."""
    return _usuario_do_token(credenciais, db)


def usuario_trocando_a_senha_provisoria(
    credenciais: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Usuario:
    """Só para a troca da própria senha: liberada com a senha provisória (é a saída dela); com o segundo passo pendente, não."""
    usuario = _usuario_do_token(credenciais, db)
    _barrar_pendencias(db, usuario, libera_senha_provisoria=True)
    return usuario


def usuario_cadastrando_o_segundo_passo(
    credenciais: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Usuario:
    """Só para cadastrar o segundo passo (`/auth/mfa/ativar` e `/auth/mfa/confirmar`), depois de a senha provisória ter sido trocada."""
    usuario = _usuario_do_token(credenciais, db)
    _barrar_pendencias(db, usuario, libera_segundo_passo=True)
    return usuario


def get_current_user_opcional(
    credenciais: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[Usuario]:
    """v1.8 - variante de `get_current_user` que devolve `None` em vez de recusar a requisição
    quando não há token (ou o token é inválido) - usada em rotas que aceitam chamada sem login
    (ex.: `/associados-master/`, hoje chamada pelo painel único, mas sem `exigir_permissao` -
    pendência a revisar, ver achado de 2026-09-15 no PLANO_PROJETO.md) e que precisam saber SE
    existe um usuário autenticado pra checar uma permissão extra (forçar cadastro duplicado),
    sem exigir login pra todo o resto do fluxo que já funciona sem ele."""
    if credenciais is None:
        return None
    try:
        # v9.6s: as mesmas regras do `get_current_user` (token vencido, conta inativa, token de antes da troca da senha, pendência na conta);
        # o que lá é recusa, aqui vale como quem não entrou
        usuario = _usuario_do_token(credenciais, db)
        _barrar_pendencias(db, usuario)
    except HTTPException:
        return None
    return usuario


# ==========================================
# AUTORIZAÇÃO (permissão por nível de acesso)
# ==========================================
def nivel_efetivo_id(usuario: Usuario) -> Optional[int]:
    """v0.2.9 - nível que vale para checagem de permissão: o impersonado (modo "ver como"),
    quando presente, senão o real. Nunca o contrário - ver `criar_access_token`."""
    return getattr(usuario, "id_nivel_impersonado", None) or usuario.id_nivel


def usuario_tem_permissao(db: Session, usuario: Usuario, codigo_permissao: str) -> bool:
    id_nivel = nivel_efetivo_id(usuario)
    if id_nivel is not None:
        existe = (
            db.query(PermissaoSistema)
            .join(perfil_permissao, perfil_permissao.c.id_permissao == PermissaoSistema.id_permissao)
            .filter(
                perfil_permissao.c.id_nivel == id_nivel,
                PermissaoSistema.codigo_permissao == codigo_permissao,
            )
            .first()
        )
        if existe is not None:
            return True

    # v2.1 - cargo em mandato vigente concede permissão automaticamente, além do nível de acesso
    # (ver app.services.mandatos.permissoes_por_mandatos_vigentes). Nunca em modo impersonação
    # ("ver como") - a checagem ali é só do nível impersonado, não das permissões extras do
    # usuário real por trás da sessão (senão o modo "ver como" vazaria acesso a mais).
    if getattr(usuario, "id_nivel_impersonado", None):
        return False
    from app.models.associados import Associado
    from app.services.mandatos import permissoes_por_mandatos_vigentes

    associado = db.query(Associado).filter(Associado.id_usuario == usuario.id_usuario).first()
    if associado is None:
        return False
    return codigo_permissao in permissoes_por_mandatos_vigentes(db, associado.id_associado)


def exigir_alguma_permissao(*codigos_permissao: str):
    """Dependency factory - basta UMA das permissões: `Depends(exigir_alguma_permissao("associados", "financeiro"))`."""

    def _checar(
        usuario: Usuario = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Usuario:
        if not any(usuario_tem_permissao(db, usuario, codigo) for codigo in codigos_permissao):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Sem permissão '" + "' nem '".join(codigos_permissao) + "'.",
            )
        return usuario

    return _checar


def exigir_permissao(codigo_permissao: str):
    """Dependency factory - use como Depends(exigir_permissao("financeiro"))."""

    def _checar(
        usuario: Usuario = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Usuario:
        if not usuario_tem_permissao(db, usuario, codigo_permissao):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Sem permissão '{codigo_permissao}'.",
            )
        return usuario

    return _checar
