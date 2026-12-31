"""v4.0 (FASE 4) - motor de inscrição genérico: pré-inscrito → confirmado (ou lista de espera,
quando o consumidor controla vaga) → presente/ausente (marcado depois do evento acontecer) ou
cancelado a qualquer momento antes disso. O motor não sabe o que é "vaga cheia" - isso é decisão
de quem chama (v4.7, vagas e lista de espera), o motor só guarda o status que foi decidido."""
import json
from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.financeiro import TituloFinanceiro
from app.models.motores import AUSENTE, CANCELADO, CONFIRMADO, LISTA_DE_ESPERA, PRESENTE, PRE_INSCRITO, STATUS_INSCRICAO, Inscricao
from app.models.pessoas import Pessoa

_TRANSICOES_VALIDAS = {
    PRE_INSCRITO: {CONFIRMADO, LISTA_DE_ESPERA, CANCELADO},
    CONFIRMADO: {CANCELADO, PRESENTE, AUSENTE},
    LISTA_DE_ESPERA: {CONFIRMADO, CANCELADO},
    CANCELADO: {PRE_INSCRITO},
    PRESENTE: set(),
    AUSENTE: set(),
}


def inscrever(
    db: Session, *, contexto_tipo: str, id_contexto: int, id_pessoa: int,
    respostas_formulario: Optional[dict], id_usuario_operador: Optional[int] = None,
    # v4.6 - só a inscrição pública (site, sem login) preenche estes três; staff/autoatendimento
    # logado (v4.0-v4.5) nunca passa nenhum, ficam None.
    codigo_checkin: Optional[str] = None, token_cancelamento: Optional[str] = None,
    consentimento_lgpd_versao: Optional[str] = None,
    # v4.7 - decidido por quem chama (app/services/vagas.py), nunca pelo motor - PRE_INSCRITO
    # (vaga reservada) ou LISTA_DE_ESPERA (não coube); `categoria_cota`/`identificador_grupo`
    # documentados em app/models/motores.py::Inscricao.
    status_inicial: str = PRE_INSCRITO, categoria_cota: Optional[str] = None,
    identificador_grupo: Optional[str] = None,
    # v5.6b - o e-mail digitado na inscrição pública (a chave da conta de visitante); quem inscreve pelo painel não passa
    email_da_inscricao: Optional[str] = None,
    # quem inscreve em evento junta a vaga, a inscrição e a cobrança numa operação só e grava no fim (app/services/vagas.py::tudo_ou_nada)
    gravar: bool = True,
) -> Inscricao:
    email_da_inscricao = email_da_inscricao.strip().lower() if email_da_inscricao else None
    if not db.query(Pessoa).filter(Pessoa.id_pessoa == id_pessoa).first():
        raise HTTPException(status_code=404, detail="Pessoa não encontrada.")

    existente = db.query(Inscricao).filter(
        Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto, Inscricao.id_pessoa == id_pessoa,
    ).first()
    if existente:
        if existente.status != CANCELADO:
            raise HTTPException(status_code=400, detail=f"Esta pessoa já está inscrita neste contexto (status '{existente.status}').")
        existente.status = status_inicial
        existente.respostas_formulario = json.dumps(respostas_formulario) if respostas_formulario else None
        existente.data_inscricao = datetime.utcnow()
        existente.categoria_cota = categoria_cota
        existente.identificador_grupo = identificador_grupo
        existente.prazo_confirmacao = None
        # a linha é a mesma, mas a inscrição é outra: o código, o link e o e-mail da anterior deixam de valer (só a inscrição pelo site tem os seus)
        existente.codigo_checkin = codigo_checkin
        existente.token_cancelamento = token_cancelamento
        existente.consentimento_lgpd_versao = consentimento_lgpd_versao
        existente.email_da_inscricao = email_da_inscricao
        return _gravar(db, existente, gravar)

    inscricao = Inscricao(
        contexto_tipo=contexto_tipo, id_contexto=id_contexto, id_pessoa=id_pessoa, status=status_inicial,
        respostas_formulario=json.dumps(respostas_formulario) if respostas_formulario else None,
        codigo_checkin=codigo_checkin, token_cancelamento=token_cancelamento,
        consentimento_lgpd_versao=consentimento_lgpd_versao, categoria_cota=categoria_cota,
        identificador_grupo=identificador_grupo, email_da_inscricao=email_da_inscricao,
    )
    db.add(inscricao)
    try:
        return _gravar(db, inscricao, gravar)
    except IntegrityError:
        # a mesma pessoa foi inscrita neste mesmo instante por outra requisição (clique duplo): vale a primeira; esta é recusada como qualquer repetição
        db.rollback()
        vencedora = db.query(Inscricao).filter(
            Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto, Inscricao.id_pessoa == id_pessoa,
        ).first()
        if vencedora is None:
            raise
        raise HTTPException(status_code=400, detail=f"Esta pessoa já está inscrita neste contexto (status '{vencedora.status}').")


def _gravar(db: Session, inscricao: Inscricao, gravar: bool) -> Inscricao:
    if gravar:
        db.commit()
        db.refresh(inscricao)
    else:
        db.flush()
    return inscricao


def alterar_status(db: Session, *, id_inscricao: int, novo_status: str, gravar: bool = True) -> Inscricao:
    if novo_status not in STATUS_INSCRICAO:
        raise HTTPException(status_code=400, detail=f"Status inválido - use um de: {', '.join(sorted(STATUS_INSCRICAO))}.")
    inscricao = db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao).first()
    if not inscricao:
        raise HTTPException(status_code=404, detail="Inscrição não encontrada.")
    if novo_status not in _TRANSICOES_VALIDAS[inscricao.status]:
        raise HTTPException(status_code=400, detail=f"Não é possível mudar de '{inscricao.status}' para '{novo_status}'.")
    _trocar_status(db, inscricao, novo_status)
    return _gravar(db, inscricao, gravar)


def _trocar_status(db: Session, inscricao: Inscricao, novo_status: str) -> None:
    """A troca só vale se a inscrição ainda está na situação que foi lida: de duas mudanças ao mesmo tempo (clique duplo, portaria e painel), uma vence e a outra é recusada."""
    db.flush()
    mudou = db.query(Inscricao).filter(Inscricao.id_inscricao == inscricao.id_inscricao, Inscricao.status == inscricao.status).update({Inscricao.status: novo_status})
    if not mudou:
        db.rollback()
        raise HTTPException(status_code=400, detail="A situação desta inscrição acabou de mudar: recarregue a página e confira.")


def cancelar_por_token(db: Session, *, token_cancelamento: str, gravar: bool = True) -> Inscricao:
    """v4.6 - autocancelamento pelo link enviado por e-mail (inscrição pública, sem login) - o
    token é o que autentica quem pode cancelar, nunca o id_inscricao sequencial (que qualquer um
    poderia adivinhar/incrementar)."""
    inscricao = db.query(Inscricao).filter(Inscricao.token_cancelamento == token_cancelamento).first()
    if not inscricao:
        raise HTTPException(status_code=404, detail="Link de cancelamento inválido.")
    if inscricao.status == CANCELADO:
        raise HTTPException(status_code=400, detail="Esta inscrição já estava cancelada.")
    if inscricao.status not in _TRANSICOES_VALIDAS or CANCELADO not in _TRANSICOES_VALIDAS[inscricao.status]:
        raise HTTPException(status_code=400, detail=f"Não é possível cancelar uma inscrição com status '{inscricao.status}'.")
    _trocar_status(db, inscricao, CANCELADO)
    return _gravar(db, inscricao, gravar)


def confirmar_por_token(db: Session, *, token_cancelamento: str) -> Inscricao:
    """v4.7 - quem foi PROMOVIDO da lista de espera confirma pelo mesmo token que já recebeu por
    e-mail (nunca um token novo/id sequencial) antes do `prazo_confirmacao` vencer."""
    inscricao = db.query(Inscricao).filter(Inscricao.token_cancelamento == token_cancelamento).first()
    if not inscricao:
        raise HTTPException(status_code=404, detail="Link de confirmação inválido.")
    if inscricao.status == LISTA_DE_ESPERA:
        # v5.5c - quem está na fila NÃO se confirma sozinho: a vaga só é dele quando o sistema o promove (sem isto, o link da fila furaria a fila e estouraria o limite de vagas)
        raise HTTPException(status_code=400, detail="Você ainda está na lista de espera: se uma vaga abrir e chegar a sua vez, você recebe um e-mail.")
    if inscricao.status not in _TRANSICOES_VALIDAS or CONFIRMADO not in _TRANSICOES_VALIDAS[inscricao.status]:
        raise HTTPException(status_code=400, detail=f"Não é possível confirmar uma inscrição com status '{inscricao.status}'.")
    from app.services.status_do_evento import encerrado_para_o_inscrito, evento_do_contexto

    evento_da_inscricao = evento_do_contexto(db, inscricao.contexto_tipo, inscricao.id_contexto)
    if evento_da_inscricao is not None and evento_da_inscricao.status == "Cancelado":
        raise HTTPException(status_code=400, detail="Este evento foi cancelado: não há mais o que confirmar.")
    if evento_da_inscricao is not None and encerrado_para_o_inscrito(evento_da_inscricao):
        raise HTTPException(status_code=400, detail="Este evento já aconteceu: não há mais o que confirmar.")
    _trocar_status(db, inscricao, CONFIRMADO)
    inscricao.prazo_confirmacao = None
    db.commit()
    db.refresh(inscricao)
    return inscricao


def resumo_publico_por_token(db: Session, *, token_cancelamento: str) -> dict:
    """v5.5c - o que a pessoa que tem o link vê na página de cancelar ou confirmar: o evento, o primeiro nome, a situação e o que dá para fazer. Só quem tem o código (secreto)
    chega aqui; nenhum dado de outra pessoa."""
    inscricao = db.query(Inscricao).filter(Inscricao.token_cancelamento == token_cancelamento).first()
    if not inscricao:
        raise HTTPException(status_code=404, detail="Link inválido: confira o endereço que veio no e-mail.")
    return resumo_publico_da_inscricao(db, inscricao)


def resumo_publico_da_inscricao(db: Session, inscricao: Inscricao) -> dict:
    """O mesmo resumo, para quem já provou ser dono da inscrição (o link secreto da v5.5c ou a conta de visitante da v5.6b): o evento, o primeiro nome, a situação e o que dá para fazer."""
    from app.models.eventos import Evento, SessaoEvento
    from app.models.pessoas import Pessoa
    from app.services.status_do_evento import encerrado_para_o_inscrito

    sessao = None
    if inscricao.contexto_tipo == "SessaoEvento":
        sessao = db.query(SessaoEvento).filter(SessaoEvento.id_sessao == inscricao.id_contexto).first()
        evento = db.query(Evento).filter(Evento.id_evento == sessao.id_evento).first() if sessao else None
    else:
        evento = db.query(Evento).filter(Evento.id_evento == inscricao.id_contexto).first()
    pessoa = db.query(Pessoa).filter(Pessoa.id_pessoa == inscricao.id_pessoa).first()
    encerrado = bool(evento and encerrado_para_o_inscrito(evento))
    transicoes = _TRANSICOES_VALIDAS.get(inscricao.status, set())
    return {
        "status": inscricao.status,
        "primeiro_nome": (pessoa.nome_completo.split()[0] if pessoa and pessoa.nome_completo else None),
        "evento": {
            "titulo": evento.titulo if evento else None, "data_hora_inicio": evento.data_hora_inicio if evento else None,
            "data_hora_fim": evento.data_hora_fim if evento else None, "endereco_avulso": evento.endereco_avulso if evento else None,
            # v5.5d - a pessoa que abre o link de um evento cancelado ou adiado precisa ver isso antes de qualquer coisa
            "status": evento.status if evento else None, "motivo_status": evento.motivo_status if evento else None,
        },
        "sessao": {"titulo": sessao.titulo, "data_hora_inicio": sessao.data_hora_inicio} if sessao else None,
        "codigo_checkin": inscricao.codigo_checkin if inscricao.status in (PRE_INSCRITO, CONFIRMADO) else None,
        "prazo_confirmacao": inscricao.prazo_confirmacao, "evento_encerrado": encerrado,
        "pode_cancelar": CANCELADO in transicoes and not encerrado,
        "pode_confirmar": inscricao.status == PRE_INSCRITO and not encerrado and not (evento and evento.status == "Cancelado"),
    }


def _exigir_titulo_da_inscricao(db: Session, inscricao: Inscricao, titulo: TituloFinanceiro, evento) -> None:
    """O título ligado à inscrição é o que se devolve quando ela é cancelada: só serve uma cobrança que seja mesmo desta inscrição."""
    from app.models.associados import Associado
    from app.models.espacos import Reserva

    def recusar(motivo: str):
        raise HTTPException(status_code=400, detail=f"Este título não pode ser a cobrança desta inscrição: {motivo}")

    if titulo.tipo_titulo != "A Receber" or titulo.id_titulo_reembolso_de is not None:
        recusar("ele não é um valor a receber.")
    if titulo.id_associado is not None and db.query(Associado.id_pessoa).filter(Associado.id_associado == titulo.id_associado).scalar() != inscricao.id_pessoa:
        recusar("ele está no nome de outra pessoa.")
    ja_ligado = (
        db.query(Inscricao.id_inscricao).filter(Inscricao.id_titulo_cobranca == titulo.id_titulo, Inscricao.id_inscricao != inscricao.id_inscricao).first()
        or db.query(Reserva.id_reserva).filter(Reserva.id_titulo_cobranca == titulo.id_titulo).first()
    )
    if ja_ligado:
        recusar("ele já é a cobrança de outra inscrição ou reserva.")
    if evento is None:
        return
    if evento.valor_base is None:
        recusar("o evento é gratuito.")
    if titulo.id_conta_contabil != evento.id_conta_contabil_receita or titulo.id_plano_contribuicao is not None or titulo.id_negociacao_parcela is not None:
        recusar("ele não é de inscrição neste evento (a conta de receita é outra, ou ele é de mensalidade).")


def vincular_cobranca(db: Session, *, id_inscricao: int, id_titulo: int) -> Inscricao:
    from app.services.reembolso_cancelamento import travar_titulo
    from app.services.status_do_evento import travar_evento

    inscricao = db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao).first()
    if not inscricao:
        raise HTTPException(status_code=404, detail="Inscrição não encontrada.")
    evento = travar_evento(db, inscricao.contexto_tipo, inscricao.id_contexto)
    # Achado de 2026-10-02 (suíte num Postgres de verdade): sem esta conferência, um id inexistente
    # virava IntegrityError (500) em produção; o SQLite, que não impõe FK, deixava passar.
    titulo = travar_titulo(db, id_titulo)
    if titulo is None:
        raise HTTPException(status_code=404, detail="Título financeiro não encontrado.")
    _exigir_titulo_da_inscricao(db, inscricao, titulo, evento)
    inscricao.id_titulo_cobranca = id_titulo
    db.commit()
    db.refresh(inscricao)
    return inscricao


def listar_inscricoes(
    db: Session, *, contexto_tipo: str, id_contexto: int,
    # v4.10 - busca/filtro pra tela de gestão de inscritos (antes só dava pra listar tudo sem
    # filtro nenhum, adequado quando o motor só tinha consumidor automático).
    busca: Optional[str] = None, status: Optional[str] = None,
) -> list[Inscricao]:
    query = db.query(Inscricao).filter(Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto)
    if status:
        query = query.filter(Inscricao.status == status)
    if busca:
        query = query.join(Pessoa, Pessoa.id_pessoa == Inscricao.id_pessoa).filter(Pessoa.nome_completo.ilike(f"%{busca}%"))
    return query.order_by(Inscricao.data_inscricao).all()


def mapear_nomes_pessoas(db: Session, ids_pessoa: list[int]) -> dict[int, str]:
    """v4.10 - o motor não tem relationship pra `Pessoa` (é genérico de propósito, não sabe o que
    está inscrevendo) - quem exibe (router) busca o nome à parte, uma consulta só pra todo o lote."""
    if not ids_pessoa:
        return {}
    linhas = db.query(Pessoa.id_pessoa, Pessoa.nome_completo).filter(Pessoa.id_pessoa.in_(set(ids_pessoa))).all()
    return {id_pessoa: nome for id_pessoa, nome in linhas}
