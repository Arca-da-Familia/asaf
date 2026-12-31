"""v2.1 - leitura de mandatos vigentes e das permissões que eles concedem. Nada aqui é
persistido/recalculado por job: cada função consulta o estado atual e responde na hora (mesmo
princípio de app/services/categoria_associado.py para o período de experiência/licença)."""
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from sqlalchemy import func

from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo, Usuario
from app.models.mandatos import Mandato
from app.services.estatuto import obter_regra_vigente

ORGAO_CONSELHO_FISCAL = "CONSELHO_FISCAL"
ORGAO_DIRETORIA = "DIRETORIA_EXECUTIVA"
PRESIDENTE = "PRESIDENTE"
VICE_PRESIDENTES = ("VICE_PRESIDENTE", "VICE_PRESIDENTE_2")
PRIMEIRO_SECRETARIO, SEGUNDO_SECRETARIO = "SECRETARIO", "VICE_SECRETARIO"
REGISTRADORES = (PRESIDENTE, PRIMEIRO_SECRETARIO, SEGUNDO_SECRETARIO)
REGISTRAR_MANDATOS = "registrar_mandatos"  # calculada (ver `pode_registrar_mandatos`): não existe na tabela de permissões


def em_exercicio_na_diretoria(db: Session, *cargos: str) -> list[Mandato]:
    """Os mandatos vigentes agora destes cargos da Diretoria Executiva."""
    return [m for m in db.query(Mandato).filter(Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo.in_(cargos)).all() if m.vigente()]


def e_o_presidente(db: Session, usuario: Usuario) -> bool:
    """Quem está operando é o Presidente em exercício?"""
    return db.query(Associado.id_associado).filter(
        Associado.id_usuario == usuario.id_usuario, Associado.id_associado.in_({m.id_associado for m in em_exercicio_na_diretoria(db, PRESIDENTE)}),
    ).first() is not None


def primeira_carga(db: Session) -> bool:
    """Ainda não houve Presidente nem Secretário em exercício desde que o sistema existe? O mandato antigo, já vencido quando foi cadastrado
    (histórico), e o que ainda vai começar não contam."""
    return db.query(Mandato.id_mandato).filter(
        Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo.in_(REGISTRADORES), Mandato.data_inicio <= datetime.utcnow(),
        Mandato.data_fim_previsto > func.coalesce(Mandato.criado_em, Mandato.data_inicio),
    ).first() is None


def pode_registrar_mandatos(db: Session, usuario: Usuario) -> bool:
    """v9.6t (decisão do Presidente, 25/11/2026) - quem registra e encerra mandato de QUALQUER cargo: o Presidente e o 1º Secretário em exercício;
    o 2º Secretário só quando não há 1º em exercício (Estatuto, art. 22, parágrafo único). A permissão `governanca` sozinha não basta.

    A primeira carga: até o primeiro Presidente ou Secretário entrar em exercício, quem gerencia os acessos registra. Não é "nenhum mandato no
    sistema": a carga pode começar por qualquer cargo sem trancar a associação. Depois disso ela não volta (o que fazer se TODOS os mandatos
    vencerem sem eleição não está decidido: pergunta ao Presidente, 23/12/2026)."""
    from app.security import usuario_tem_permissao  # import local: app.security importa este módulo

    if getattr(usuario, "id_nivel_impersonado", None):
        return False  # "ver como" só lê
    em_exercicio = em_exercicio_na_diretoria(db, *REGISTRADORES)
    if any(m.cargo_codigo == PRIMEIRO_SECRETARIO for m in em_exercicio):
        em_exercicio = [m for m in em_exercicio if m.cargo_codigo != SEGUNDO_SECRETARIO]
    if not em_exercicio:
        return primeira_carga(db) and usuario_tem_permissao(db, usuario, "gerenciar_acesso")
    return db.query(Associado.id_associado).filter(
        Associado.id_usuario == usuario.id_usuario, Associado.id_associado.in_({m.id_associado for m in em_exercicio}),
    ).first() is not None


def e_a_propria_pessoa(db: Session, usuario: Usuario, id_associado: int) -> bool:
    """O associado é a mesma PESSOA de quem está operando? (pela pessoa, não pelo número do cadastro)"""
    id_pessoa = db.query(Associado.id_pessoa).filter(Associado.id_associado == id_associado).scalar()
    return id_pessoa is not None and db.query(Associado.id_associado).filter(
        Associado.id_usuario == usuario.id_usuario, Associado.id_pessoa == id_pessoa,
    ).first() is not None


def esperar_a_vez_nos_mandatos(db: Session) -> None:
    """Quem registra ou encerra mandato entra numa fila (trava uma linha do banco até o fim da transação): duas pessoas ao mesmo tempo não dão posse
    a dois titulares nem encerram duas vezes. O que esta sessão já tinha lido é relido depois da espera."""
    db.query(Catalogo.id_catalogo).filter(Catalogo.chave == "titulo_cargo").with_for_update().first()
    db.expire_all()


def vagas_do_cargo(db: Session, orgao_codigo: str, cargo_codigo: str) -> int:
    """Quantas pessoas podem ocupar o cargo ao mesmo tempo: cada cargo da Diretoria Executiva tem um titular (Art. 19) e o Conselho
    Fiscal tem três membros (Art. 24, parâmetro `VAGAS_CONSELHO_FISCAL`, nunca fixo em código como as demais regras do estatuto)."""
    if orgao_codigo == ORGAO_CONSELHO_FISCAL and cargo_codigo == ORGAO_CONSELHO_FISCAL:
        return int(obter_regra_vigente(db, "VAGAS_CONSELHO_FISCAL", "3") or "3")
    return 1


def mandatos_que_ocupam_a_vaga(
    db: Session, orgao_codigo: str, cargo_codigo: str, inicio: datetime, fim: datetime, agora: Optional[datetime] = None,
) -> list[Mandato]:
    """Mandatos do mesmo órgão e cargo cujo período se sobrepõe ao pedido [inicio, fim). Um mandato encerrado antes do prazo deixa de ocupar
    a vaga no instante do encerramento; por isso um mandato que já começou (início hoje ou antes) conta a partir de AGORA, e a posse de
    quem substitui no mesmo dia de uma vacância passa."""
    momento = agora or datetime.utcnow()
    comeca_em = inicio if fim <= momento else max(inicio, momento)
    fim_da_ocupacao = func.coalesce(Mandato.data_fim_efetivo, Mandato.data_fim_previsto)
    return (
        db.query(Mandato)
        .filter(
            Mandato.orgao_codigo == orgao_codigo, Mandato.cargo_codigo == cargo_codigo,
            Mandato.data_inicio < fim, fim_da_ocupacao > comeca_em,
        )
        .all()
    )


def mandatos_vigentes_do_associado(db: Session, id_associado: int, em: Optional[datetime] = None) -> list[Mandato]:
    momento = em or datetime.utcnow()
    candidatos = (
        db.query(Mandato)
        .filter(
            Mandato.id_associado == id_associado,
            Mandato.data_inicio <= momento,
            Mandato.data_fim_previsto >= momento,
        )
        .all()
    )
    return [m for m in candidatos if m.vigente(momento)]


def permissoes_por_mandatos_vigentes(db: Session, id_associado: int, em: Optional[datetime] = None) -> set[str]:
    """Une `metadados["permissoes"]` de cada cargo (catálogo `titulo_cargo`) de todo mandato
    vigente do associado agora. Usada por `app.security.usuario_tem_permissao` - cargo concede
    permissão automaticamente enquanto o mandato estiver vigente, sem intervenção manual."""
    mandatos = mandatos_vigentes_do_associado(db, id_associado, em=em)
    if not mandatos:
        return set()

    catalogo_cargo = db.query(Catalogo).filter(Catalogo.chave == "titulo_cargo").first()
    if not catalogo_cargo:
        return set()

    codigos_cargo = {m.cargo_codigo for m in mandatos}
    opcoes = (
        db.query(OpcaoCatalogo)
        .filter(OpcaoCatalogo.id_catalogo == catalogo_cargo.id_catalogo, OpcaoCatalogo.codigo.in_(codigos_cargo))
        .all()
    )
    permissoes: set[str] = set()
    for opcao in opcoes:
        if opcao.metadados and isinstance(opcao.metadados.get("permissoes"), list):
            permissoes.update(opcao.metadados["permissoes"])
    return permissoes


def mandatos_vencendo(db: Session, dias: int = 90) -> list[dict]:
    """Alerta de mandato vencendo (90/30/7 dias) - calculado sob demanda na leitura, nunca por
    job/cron que pode falhar em silêncio. Só considera mandato hoje vigente (encerramento
    antecipado já resolvido não "vence" de novo)."""
    agora = datetime.utcnow()
    limite = agora + timedelta(days=dias)
    candidatos = (
        db.query(Mandato)
        .filter(
            Mandato.data_fim_efetivo.is_(None),
            Mandato.data_inicio <= agora,
            Mandato.data_fim_previsto >= agora,
            Mandato.data_fim_previsto <= limite,
        )
        .order_by(Mandato.data_fim_previsto)
        .all()
    )
    return [
        {"mandato": m, "dias_restantes": (m.data_fim_previsto - agora).days}
        for m in candidatos
    ]
