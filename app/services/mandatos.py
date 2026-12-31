"""v2.1 - leitura de mandatos vigentes e das permissões que eles concedem. Nada aqui é
persistido/recalculado por job: cada função consulta o estado atual e responde na hora (mesmo
princípio de app/services/categoria_associado.py para o período de experiência/licença)."""
from datetime import date, datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo, Usuario
from app.models.mandatos import Mandato
from app.services.estatuto import obter_regra_vigente
from app.services.fuso import comeco_do_dia_em_belem, dia_em_belem, hoje_em_belem

ORGAO_CONSELHO_FISCAL = "CONSELHO_FISCAL"
ORGAO_DIRETORIA = "DIRETORIA_EXECUTIVA"
PRESIDENTE = "PRESIDENTE"
VICE_PRESIDENTES = ("VICE_PRESIDENTE", "VICE_PRESIDENTE_2")
PRIMEIRO_SECRETARIO, SEGUNDO_SECRETARIO = "SECRETARIO", "VICE_SECRETARIO"
REGISTRADORES = (PRESIDENTE, PRIMEIRO_SECRETARIO, SEGUNDO_SECRETARIO)
# Os cargos do Estatuto (arts. 19 e 24) e o órgão de cada um: só nele o cargo se registra e dá poder. Cargo ou órgão novo do catálogo não entra aqui.
ORGAO_DO_CARGO = {ORGAO_CONSELHO_FISCAL: ORGAO_CONSELHO_FISCAL} | dict.fromkeys(
    (PRESIDENTE, *VICE_PRESIDENTES, PRIMEIRO_SECRETARIO, SEGUNDO_SECRETARIO, "TESOUREIRO", "VICE_TESOUREIRO"), ORGAO_DIRETORIA,
)
REGISTRAR_MANDATOS = "registrar_mandatos"  # calculada (ver `pode_registrar_mandatos`): não existe na tabela de permissões
ATO_DO_INTERINO = "Interino (Estatuto, art. 21, parágrafo único)"  # o começo do ato de quem assume a Presidência interinamente
REDIGIR_ATAS = "redigir_atas"  # calculada também (ver `redige_atas_no_lugar_do_1o`)


def em_exercicio_na_diretoria(db: Session, *cargos: str, em: Optional[datetime] = None) -> list[Mandato]:
    """Os mandatos vigentes (agora, ou no instante `em`) destes cargos da Diretoria Executiva."""
    return [m for m in db.query(Mandato).filter(Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo.in_(cargos)).all() if m.vigente(em)]


def contas_da_diretoria(db: Session, em: Optional[datetime] = None) -> set[int]:
    """As contas ativas de quem está em exercício na Diretoria Executiva (o Conselho Fiscal não é Diretoria)."""
    ids = {m.id_associado for m in db.query(Mandato).filter(Mandato.orgao_codigo == ORGAO_DIRETORIA).all() if m.vigente(em)}
    return {i for (i,) in db.query(Usuario.id_usuario).join(Associado, Associado.id_usuario == Usuario.id_usuario).filter(
        Associado.id_associado.in_(ids), Usuario.ativo.is_(True),
    )}


def quem_registra_mandatos(db: Session, em: Optional[datetime] = None) -> list[Mandato]:
    """Os mandatos de quem registra: o Presidente e o 1º Secretário em exercício; o 2º Secretário, só quando não há 1º."""
    em_exercicio = em_exercicio_na_diretoria(db, *REGISTRADORES, em=em)
    if any(m.cargo_codigo == PRIMEIRO_SECRETARIO for m in em_exercicio):
        em_exercicio = [m for m in em_exercicio if m.cargo_codigo != SEGUNDO_SECRETARIO]
    return em_exercicio


def so_registra_quem_nao_tem_acesso(db: Session, em: Optional[datetime] = None) -> bool:
    """Há quem registre mandatos pelo cargo, mas ninguém deles tem conta ativa no sistema? (o segundo passo por cadastrar não conta: a pessoa
    entra e o cadastra)"""
    ids = {m.id_associado for m in quem_registra_mandatos(db, em)}
    return bool(ids) and db.query(Usuario.id_usuario).join(Associado, Associado.id_usuario == Usuario.id_usuario).filter(
        Associado.id_associado.in_(ids), Usuario.ativo.is_(True),
    ).first() is None


def momentos_sem_quem_registre(db: Session, agora: datetime) -> set[datetime]:
    """Agora e nos dias em que começa um mandato já marcado de quem registra: quando só registraria quem não tem acesso ao sistema?"""
    marcados = {
        m.comeca_em for m in db.query(Mandato).filter(Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo.in_(REGISTRADORES)).all()
        if m.comeca_em > agora and m.vigente(m.comeca_em)
    }
    return {momento for momento in {agora, *marcados} if so_registra_quem_nao_tem_acesso(db, momento)}


def recusar_se_ninguem_mais_registrar(db: Session, antes: set[datetime], agora: datetime) -> None:
    """Resposta do Presidente (30/12/2026): não se desativa a conta (desligamento, junção de cadastros) de quem é o único que registra mandatos. `antes` é o
    `momentos_sem_quem_registre` de antes da mudança: o que já estava assim não é culpa dela. Quem chama entrou na fila dos mandatos e ainda não gravou."""
    db.flush()
    novos = momentos_sem_quem_registre(db, agora) - antes
    if novos:
        db.rollback()
        quando = "" if agora in novos else f" a partir de {dia_em_belem(min(novos))}"
        raise HTTPException(status_code=400, detail=(
            f"Nada foi gravado: esta é a única pessoa com acesso ao sistema que registra mandatos{quando}. Registre antes, em Governança > Mandatos, quem fica no "
            "cargo (o novo Presidente ou o 1º Secretário), já com acesso ao sistema."
        ))


def recusar_se_tem_cargo(db: Session, id_associado: int) -> None:
    """Quem ocupa um cargo só é desligado (ou juntado a um cadastro desligado) depois de deixar o cargo: senão ficaria nele, e no site, sem acesso ao
    sistema. Quem chama entrou na fila dos mandatos e ainda não gravou."""
    db.flush()
    vigentes = mandatos_vigentes_do_associado(db, id_associado)
    if not vigentes:
        return
    da_presidencia = any((m.orgao_codigo, m.cargo_codigo) == (ORGAO_DIRETORIA, PRESIDENTE) for m in vigentes)
    rotulos = dict(db.query(OpcaoCatalogo.codigo, OpcaoCatalogo.rotulo).join(Catalogo, Catalogo.id_catalogo == OpcaoCatalogo.id_catalogo).filter(
        Catalogo.chave == "titulo_cargo",
    ).all())
    cargos = ", ".join(sorted({rotulos.get(m.cargo_codigo, m.cargo_codigo) for m in vigentes}))
    db.rollback()
    raise HTTPException(status_code=400, detail=(
        f"Nada foi gravado: esta pessoa ocupa um cargo em vigor ({cargos}). Antes, em Governança > Mandatos, "
        + ("peça a troca do Presidente, que outra pessoa da Diretoria confirma." if da_presidencia else "encerre o mandato.")
        + " Quem registra mandatos é o Presidente ou o 1º Secretário."
    ))


def ja_houve_em_exercicio(db: Session, *cargos: str) -> bool:
    """Alguém já exerceu algum destes cargos desde que o sistema existe? O mandato antigo, já vencido quando foi cadastrado (histórico), e o que ainda
    vai começar não contam."""
    hoje = hoje_em_belem()
    return any(
        m.data_inicio.date() <= hoje and (m.criado_em is None or m.data_fim_previsto.date() >= hoje_em_belem(m.criado_em))
        for m in db.query(Mandato).filter(Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo.in_(cargos)).all()
    )


def primeira_carga(db: Session) -> bool:
    """Ainda não houve Presidente nem Secretário em exercício desde que o sistema existe?"""
    return not ja_houve_em_exercicio(db, *REGISTRADORES)


def pode_registrar_mandatos(db: Session, usuario: Usuario) -> bool:
    """v9.6t (decisão do Presidente, 25/11/2026) - quem registra e encerra mandato de QUALQUER cargo: o Presidente e o 1º Secretário em exercício;
    o 2º Secretário só quando não há 1º em exercício (Estatuto, art. 22, parágrafo único). A permissão `governanca` sozinha não basta.

    A primeira carga: até o primeiro Presidente ou Secretário entrar em exercício, quem gerencia os acessos registra. Não é "nenhum mandato no
    sistema": a carga pode começar por qualquer cargo sem trancar a associação. Depois disso ela não volta (o que fazer se TODOS os mandatos
    vencerem sem eleição não está decidido: pergunta ao Presidente, 23/12/2026)."""
    from app.security import usuario_tem_permissao  # import local: app.security importa este módulo

    if getattr(usuario, "id_nivel_impersonado", None):
        return False  # "ver como" só lê
    em_exercicio = quem_registra_mandatos(db)
    if not em_exercicio:
        return primeira_carga(db) and usuario_tem_permissao(db, usuario, "gerenciar_acesso")
    return db.query(Associado.id_associado).filter(
        Associado.id_usuario == usuario.id_usuario, Associado.id_associado.in_({m.id_associado for m in em_exercicio}),
    ).first() is not None


def redige_atas_no_lugar_do_1o(db: Session, usuario: Usuario) -> bool:
    """A Ata é tarefa do 1º Secretário (Estatuto, art. 22); sem 1º em exercício, o 2º a faz no lugar dele (resposta do Presidente, 30/12/2026). Quem tem
    `governanca` a abre como sempre."""
    if getattr(usuario, "id_nivel_impersonado", None):
        return False  # "ver como" só lê
    substitutos = {m.id_associado for m in quem_registra_mandatos(db) if m.cargo_codigo == SEGUNDO_SECRETARIO}
    return bool(substitutos) and db.query(Associado.id_associado).filter(
        Associado.id_usuario == usuario.id_usuario, Associado.id_associado.in_(substitutos),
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
    db: Session, orgao_codigo: str, cargo_codigo: str, inicio: date, fim: date, agora: Optional[datetime] = None,
) -> list[Mandato]:
    """Mandatos do mesmo órgão e cargo que têm algum dia em comum com o pedido (de `inicio` a `fim`, os dois inteiros). Um mandato encerrado
    antes do prazo deixa de ocupar a vaga no instante do encerramento; por isso um mandato que já começou (início hoje ou antes) conta a partir
    de AGORA, e a posse de quem substitui no mesmo dia de uma vacância passa."""
    momento = agora or datetime.utcnow()
    hoje = hoje_em_belem(momento)
    em_curso = inicio <= hoje <= fim
    comeca, a_partir_de = (hoje, momento) if em_curso else (inicio, comeco_do_dia_em_belem(inicio))

    return [
        m for m in db.query(Mandato).filter(Mandato.orgao_codigo == orgao_codigo, Mandato.cargo_codigo == cargo_codigo).all()
        if m.data_inicio.date() <= fim and m.data_fim_previsto.date() >= comeca
        and (m.data_fim_efetivo is None or m.data_fim_efetivo > a_partir_de)
    ]


def sucessao_no_mesmo_dia(ocupantes: list[Mandato], id_associado: int, inicio: date, fim: date, vagas: int) -> tuple[list[Mandato], list[Mandato]]:
    """O mandato antigo termina no dia da posse do novo (decisão do Presidente, 30/12/2026). Dos `ocupantes` da vaga, devolve (quem deixa o cargo para
    o mandato pedido entrar, quem entra no último dia do mandato pedido). Num cargo de várias vagas, cada posse toma um lugar só: o da própria pessoa,
    se ela já estava, ou o do mandato mais antigo que termina no dia."""
    faltam = len(ocupantes) - vagas + 1

    def precisos(candidatos: list[Mandato]) -> list[Mandato]:
        candidatos = sorted(candidatos, key=lambda m: (m.id_associado != id_associado, m.id_mandato))
        return [m for i, m in enumerate(candidatos) if i < faltam or m.id_associado == id_associado]

    entram = precisos([m for m in ocupantes if m.data_inicio.date() == fim])
    faltam -= len(entram)
    return precisos([m for m in ocupantes if m.data_fim_previsto.date() == inicio]), entram


def e_interino(mandato: Mandato) -> bool:
    """Ocupa a Presidência provisoriamente? (só a posse do Vice-Presidente que assume grava a marca)"""
    return mandato.cargo_codigo == PRESIDENTE and bool(mandato.interino)


def mandatos_vigentes_do_associado(db: Session, id_associado: int, em: Optional[datetime] = None) -> list[Mandato]:
    return [m for m in db.query(Mandato).filter(Mandato.id_associado == id_associado).all() if m.vigente(em)]


def cargos_vigentes_do_associado(db: Session, id_associado: int, em: Optional[datetime] = None) -> set[str]:
    """Os códigos dos cargos que a pessoa ocupa, só os que estão no órgão a que o cargo pertence: é deles que vem o poder do cargo."""
    return {m.cargo_codigo for m in mandatos_vigentes_do_associado(db, id_associado, em) if cargo_e_do_orgao(m.orgao_codigo, m.cargo_codigo)}


def cargo_e_do_orgao(orgao_codigo: str, cargo_codigo: str) -> bool:
    return ORGAO_DO_CARGO.get(cargo_codigo, orgao_codigo) == orgao_codigo


def permissoes_por_mandatos_vigentes(db: Session, id_associado: int, em: Optional[datetime] = None) -> set[str]:
    """Une `metadados["permissoes"]` de cada cargo (catálogo `titulo_cargo`) de todo mandato
    vigente do associado agora. Usada por `app.security.usuario_tem_permissao` - cargo concede
    permissão automaticamente enquanto o mandato estiver vigente, sem intervenção manual."""
    codigos_cargo = cargos_vigentes_do_associado(db, id_associado, em)
    if not codigos_cargo:
        return set()

    catalogo_cargo = db.query(Catalogo).filter(Catalogo.chave == "titulo_cargo").first()
    if not catalogo_cargo:
        return set()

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


def mandatos_vencendo(db: Session, dias: int = 90, agora: Optional[datetime] = None) -> list[dict]:
    """Alerta de mandato vencendo (90/30/7 dias) - calculado sob demanda na leitura, nunca por
    job/cron que pode falhar em silêncio. Só considera mandato hoje vigente (encerramento
    antecipado já resolvido não "vence" de novo; o que já tem sucessor marcado segue no aviso). No último dia faltam 0 dias."""
    agora = agora or datetime.utcnow()
    hoje = hoje_em_belem(agora)
    candidatos = db.query(Mandato).order_by(Mandato.data_fim_previsto).all()
    vencendo = [{"mandato": m, "dias_restantes": (m.data_fim_previsto.date() - hoje).days} for m in candidatos if m.vigente(agora)]
    return [v for v in vencendo if v["dias_restantes"] <= dias]
