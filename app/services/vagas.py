"""v4.7 (FASE 4) - vagas com trava real sob concorrência, cotas por categoria e lista de espera
com promoção automática (prazo pra confirmar antes de passar ao próximo).

**A trava é sempre um UPDATE atômico condicionado** (`WHERE vagas_ocupadas < limite`), nunca um
SELECT que conta e só depois decide se insere - entre o SELECT e o INSERT existe uma janela onde
duas requisições concorrentes podem ler a mesma contagem e ambas passarem, estourando o limite.
Um único UPDATE com a condição na cláusula WHERE é atômico no próprio banco (Postgres e SQLite
inclusive - nenhuma extensão específica de dialeto, ao contrário da `EXCLUDE USING gist` da v4.3):
o SGBD nunca deixa duas transações aplicarem o mesmo UPDATE condicionado sobre a mesma linha ao
mesmo tempo sem serializar uma depois da outra, então só uma consegue quando resta 1 vaga.

Cota por categoria (`CotaInscricaoEvento`) é opcional por evento/sessão: existindo qualquer cota
pra um contexto, ELA passa a controlar a vaga de cada categoria; sem nenhuma cota configurada, o
limite genérico do evento/sessão (`Evento.vagas`/`SessaoEvento.vagas`) vale pra todo mundo, como
já era desde a v4.5 (só que agora de verdade, não só como metadado)."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from typing import NamedTuple, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config_cache import obter_configuracao
from app.models.associados import Associado
from app.models.eventos import STATUS_EVENTO_CANCELADO, CotaInscricaoEvento, Evento, SessaoEvento
from app.models.financeiro import TituloFinanceiro
from app.models.motores import AUSENTE, CANCELADO, CONFIRMADO, LISTA_DE_ESPERA, PRE_INSCRITO, PRESENTE, Inscricao
from app.models.pessoas import Pessoa
from app.services import inscricao as servico_inscricao
from app.services import auditoria_financeira, reembolso_cancelamento
from app.services import status_do_evento as servico_status_do_evento
from app.services.site_publico import link_para_cancelar_inscricao, link_para_confirmar_inscricao
from app.services import notificacoes, notificacoes_painel
from app.services.formato import reais
from app.services.fuso import ROTULO_DO_FUSO, dia_e_hora_em_belem

CATEGORIA_ASSOCIADO = "ASSOCIADO"
CATEGORIA_COMUNIDADE_EXTERNA = "COMUNIDADE_EXTERNA"

_MODELO_POR_CONTEXTO = {"Evento": (Evento, "id_evento"), "SessaoEvento": (SessaoEvento, "id_sessao")}


@contextmanager
def tudo_ou_nada(db: Session):
    """A vaga, a inscrição, o cupom, a cobrança e a devolução são gravados juntos no fim; se algo é recusado no meio, nada fica. As funções deste módulo que
    mexem em vaga só preparam a mudança: quem grava é quem abriu este bloco. E-mail, só depois dele."""
    try:
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def categoria_da_pessoa(db: Session, *, id_pessoa: int) -> str:
    """Derivada, nunca escolhida à mão por quem se inscreve - tem `Associado` vinculado à
    `Pessoa` (qualquer situação, mesmo licenciado - a cota não é sobre estar em dia, é sobre ser
    ou não da comunidade interna) = ASSOCIADO, senão COMUNIDADE_EXTERNA."""
    tem_associado = db.query(Associado).filter(Associado.id_pessoa == id_pessoa).first() is not None
    return CATEGORIA_ASSOCIADO if tem_associado else CATEGORIA_COMUNIDADE_EXTERNA


def categoria_da_inscricao(db: Session, *, id_pessoa: int, pelo_site: bool) -> str:
    """No site, sem login, ninguém prova de quem é o CPF que digitou: a inscrição vale sempre como da comunidade externa (vaga e preço), e a resposta é a mesma para qualquer
    CPF. Cota e preço de associado são de quem entra no sistema, ou de quem a secretaria inscreve. Quem veio pelo site tem `token_cancelamento`."""
    return CATEGORIA_COMUNIDADE_EXTERNA if pelo_site else categoria_da_pessoa(db, id_pessoa=id_pessoa)


def _existe_alguma_cota(db: Session, *, contexto_tipo: str, id_contexto: int) -> bool:
    return db.query(CotaInscricaoEvento).filter(
        CotaInscricaoEvento.contexto_tipo == contexto_tipo, CotaInscricaoEvento.id_contexto == id_contexto,
    ).first() is not None


def reservar_vaga(db: Session, *, contexto_tipo: str, id_contexto: int, categoria: str) -> tuple[bool, Optional[str]]:
    """Tenta ocupar 1 vaga agora, atomicamente. Retorna (conseguiu, categoria_cota) -
    `categoria_cota` é a categoria quando o evento/sessão tem cota configurada (guardado em
    `Inscricao.categoria_cota` pra liberar/promover a fonte certa depois, com ou sem sucesso na
    reserva), ou `None` quando não há cota nenhuma (bucket genérico do evento/sessão, ou nem
    limite nenhum declarado)."""
    if _existe_alguma_cota(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto):
        atualizadas = db.query(CotaInscricaoEvento).filter(
            CotaInscricaoEvento.contexto_tipo == contexto_tipo, CotaInscricaoEvento.id_contexto == id_contexto,
            CotaInscricaoEvento.categoria == categoria, CotaInscricaoEvento.vagas_ocupadas < CotaInscricaoEvento.vagas_limite,
        ).update({CotaInscricaoEvento.vagas_ocupadas: CotaInscricaoEvento.vagas_ocupadas + 1}, synchronize_session=False)
        return (atualizadas > 0), categoria

    modelo, campo_id = _MODELO_POR_CONTEXTO[contexto_tipo]
    campo_pk = getattr(modelo, campo_id)
    registro = db.query(modelo).filter(campo_pk == id_contexto).first()
    if registro is None or registro.vagas is None:
        return True, None  # sem limite declarado - sempre cabe, nenhum contador é tocado

    atualizadas = db.query(modelo).filter(
        campo_pk == id_contexto, modelo.vagas_ocupadas < modelo.vagas,
    ).update({modelo.vagas_ocupadas: modelo.vagas_ocupadas + 1}, synchronize_session=False)
    return (atualizadas > 0), None


def liberar_vaga(db: Session, *, contexto_tipo: str, id_contexto: int, categoria_cota: Optional[str]) -> None:
    """Libera exatamente a fonte usada na reserva (a cota da categoria, ou o bucket genérico) -
    nunca decrementa uma fonte diferente. Só chamar pra quem realmente ocupava vaga (estava
    PRE_INSCRITO/CONFIRMADO) - nunca pra quem estava em LISTA_DE_ESPERA, que não tinha nada
    reservado."""
    if categoria_cota is not None:
        db.query(CotaInscricaoEvento).filter(
            CotaInscricaoEvento.contexto_tipo == contexto_tipo, CotaInscricaoEvento.id_contexto == id_contexto,
            CotaInscricaoEvento.categoria == categoria_cota, CotaInscricaoEvento.vagas_ocupadas > 0,
        ).update({CotaInscricaoEvento.vagas_ocupadas: CotaInscricaoEvento.vagas_ocupadas - 1}, synchronize_session=False)
        return

    modelo, campo_id = _MODELO_POR_CONTEXTO[contexto_tipo]
    campo_pk = getattr(modelo, campo_id)
    registro = db.query(modelo).filter(campo_pk == id_contexto).first()
    if registro is None or registro.vagas is None:
        return
    db.query(modelo).filter(campo_pk == id_contexto, modelo.vagas_ocupadas > 0).update(
        {modelo.vagas_ocupadas: modelo.vagas_ocupadas - 1}, synchronize_session=False,
    )


def inscrever_com_controle_de_vaga(
    db: Session, *, contexto_tipo: str, id_contexto: int, id_pessoa: int, respostas_formulario: Optional[dict],
    codigo_checkin: Optional[str] = None, token_cancelamento: Optional[str] = None,
    consentimento_lgpd_versao: Optional[str] = None, identificador_grupo: Optional[str] = None,
    email_da_inscricao: Optional[str] = None,
) -> Inscricao:
    """Ponto de entrada único pra inscrever alguém respeitando vaga/cota - acima do limite, vira
    LISTA_DE_ESPERA automaticamente, nunca um erro pra quem se inscreve (a pessoa está na fila,
    não foi recusada). Chamar dentro de `tudo_ou_nada`: a inscrição recusada (já inscrita, pessoa
    inexistente...) desfaz também a vaga reservada para ela."""
    evento = servico_status_do_evento.travar_evento(db, contexto_tipo, id_contexto)
    if evento is not None:
        servico_status_do_evento.exigir_evento_aceita_inscricao(evento)  # de novo, com o evento já travado: ele pode ter sido cancelado agora
    categoria = categoria_da_inscricao(db, id_pessoa=id_pessoa, pelo_site=token_cancelamento is not None)
    conseguiu, categoria_cota = reservar_vaga(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria=categoria)
    status_inicial = PRE_INSCRITO if conseguiu else LISTA_DE_ESPERA
    return servico_inscricao.inscrever(
        db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, id_pessoa=id_pessoa,
        respostas_formulario=respostas_formulario, codigo_checkin=codigo_checkin,
        token_cancelamento=token_cancelamento, consentimento_lgpd_versao=consentimento_lgpd_versao,
        status_inicial=status_inicial, categoria_cota=categoria_cota, identificador_grupo=identificador_grupo,
        email_da_inscricao=email_da_inscricao, gravar=False,
    )


# Quem está nestes status ocupa uma vaga do evento/sessão; lista de espera e cancelado não ocupam.
_OCUPAM_VAGA = {PRE_INSCRITO, CONFIRMADO, PRESENTE, AUSENTE}


class MudancaPeloPainel(NamedTuple):
    inscricao: Inscricao
    devolucao: Optional[TituloFinanceiro]  # a que o Financeiro vai confirmar
    acordo_com_outras_dividas: bool = False  # a cobrança virou parcela junto com outras: o sistema não separa quanto é dela
    id_devolucao_desfeita: Optional[int] = None  # a inscrição voltou antes de o Financeiro pagar


def alterar_status_com_controle_de_vaga(
    db: Session, *, id_inscricao: int, novo_status: str, pela_asaf: bool = False, id_usuario: Optional[int] = None,
) -> MudancaPeloPainel:
    """Mudança de status feita por quem opera o painel, com o mesmo controle de vaga do cancelamento por link: quem deixa de ocupar vaga (cancelado,
    volta à lista de espera) a devolve e o próximo da fila é promovido; quem passa a ocupar (cancelado que volta, espera confirmada à mão) só entra
    se houver vaga livre. Sem isto o contador ficava parado (2/2 depois de cancelar) e a fila nunca andava pelo painel.

    Quem é cancelado depois de pagar (tudo ou uma parte) tem a devolução pedida aqui, pela regra do prazo (inteira com `pela_asaf`), e o Financeiro confirma ao registrar o
    pagamento dela (decisões do Presidente, 30/12/2026): `id_usuario`, quem pediu, não é quem paga. Se o cancelamento foi engano e a inscrição volta antes disso, o pedido é desfeito."""
    promovida = None
    with tudo_ou_nada(db):
        mudanca, promovida = _alterar_status_na_mesma_operacao(db, id_inscricao=id_inscricao, novo_status=novo_status, pela_asaf=pela_asaf, id_usuario=id_usuario)
    _atualizar_situacao_do_associado(db, mudanca.inscricao)
    _avisar_quem_foi_chamado(db, promovida)
    return mudanca


def _pedir_devolucao(db: Session, inscricao: Inscricao, pela_asaf: bool, id_usuario: Optional[int]) -> MudancaPeloPainel:
    cobranca = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    if cobranca is not None and cobranca.status == "Renegociado" and reembolso_cancelamento.negociado_com_outras_dividas(db, cobranca):
        return MudancaPeloPainel(inscricao, None, True)
    devolucao = _reembolsar_inscricao_se_devido(
        db, inscricao=inscricao, contexto_tipo=inscricao.contexto_tipo, id_contexto=inscricao.id_contexto, pela_asaf=pela_asaf, id_usuario=id_usuario,
    )
    if devolucao is not None:
        notificacoes_painel.notificar(
            db, notificacoes_painel.usuarios_que_podem(db, "financeiro"), tipo="devolucao_a_confirmar", titulo="Devolução de inscrição a confirmar",
            texto=f"{devolucao.descricao}: {reais(devolucao.valor_original)}. Confira e registre o pagamento.", link="/financeiro/saidas",
        )
    return MudancaPeloPainel(inscricao, devolucao)


def _desfazer_o_pedido_de_devolucao(db: Session, inscricao: Inscricao) -> Optional[int]:
    evento = servico_status_do_evento.evento_do_contexto(db, inscricao.contexto_tipo, inscricao.id_contexto)
    cobranca = reembolso_cancelamento.travar_titulo(db, inscricao.id_titulo_cobranca)
    if cobranca is None or evento is None or evento.status == STATUS_EVENTO_CANCELADO:
        return None
    devolucao = reembolso_cancelamento.devolucao_de(db, cobranca)
    if devolucao is None or (devolucao := reembolso_cancelamento.travar_titulo(db, devolucao.id_titulo)).saldo_devedor < devolucao.valor_original:
        return None  # já saiu dinheiro: a inscrição que volta é cobrada de novo
    auditoria_financeira.exigir_titulo_destravado(db, devolucao.id_titulo, f"desfazer a devolução (título nº {devolucao.id_titulo}) desta inscrição")
    devolucao.status, devolucao.saldo_devedor = "Cancelado", Decimal("0")
    db.flush()
    return devolucao.id_titulo


def _alterar_status_na_mesma_operacao(
    db: Session, *, id_inscricao: int, novo_status: str, pela_asaf: bool, id_usuario: Optional[int],
) -> tuple[MudancaPeloPainel, Optional[Inscricao]]:
    """(o que mudou, quem foi chamado da fila para o lugar dela)"""
    contexto = db.query(Inscricao.contexto_tipo, Inscricao.id_contexto).filter(Inscricao.id_inscricao == id_inscricao).first()
    evento = servico_status_do_evento.travar_evento(db, *contexto) if contexto is not None else None
    if pela_asaf and evento is not None and servico_status_do_evento.encerrado_para_o_inscrito(evento):
        raise HTTPException(status_code=400, detail="Este evento já aconteceu: a inscrição não pode mais ser cancelada pela ASAF.")
    alvo = db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao).populate_existing().first()
    if alvo is None or alvo.contexto_tipo not in _MODELO_POR_CONTEXTO or novo_status not in servico_inscricao._TRANSICOES_VALIDAS.get(alvo.status, set()):
        # inscrição inexistente, de um contexto sem controle de vaga (projeto...) ou transição inválida: o caminho padrão, sem tocar em contador nenhum
        return MudancaPeloPainel(servico_inscricao.alterar_status(db, id_inscricao=id_inscricao, novo_status=novo_status, gravar=False), None), None

    anterior, contexto_tipo, id_contexto, categoria_cota = alvo.status, alvo.contexto_tipo, alvo.id_contexto, alvo.categoria_cota
    ocupava, vai_ocupar = anterior in _OCUPAM_VAGA, novo_status in _OCUPAM_VAGA

    if vai_ocupar and not ocupava:
        conseguiu, nova_categoria_cota = reservar_vaga(
            db, contexto_tipo=contexto_tipo, id_contexto=id_contexto,
            categoria=categoria_da_inscricao(db, id_pessoa=alvo.id_pessoa, pelo_site=alvo.token_cancelamento is not None),
        )
        if not conseguiu:
            raise HTTPException(status_code=400, detail="Não há vaga livre neste evento: a pessoa continua onde estava. Libere uma vaga (cancelando outra inscrição) e tente de novo.")
        alvo.categoria_cota = nova_categoria_cota
    atualizada = servico_inscricao.alterar_status(db, id_inscricao=id_inscricao, novo_status=novo_status, gravar=False)
    mudanca = MudancaPeloPainel(atualizada, None)
    if vai_ocupar and not ocupava:
        if anterior == CANCELADO:
            mudanca = mudanca._replace(id_devolucao_desfeita=_desfazer_o_pedido_de_devolucao(db, atualizada))
        _cobrar_quem_ocupou_a_vaga(db, atualizada)
    elif not vai_ocupar:
        _passar_cobranca_adiante(db, atualizada)
        if novo_status == CANCELADO:
            mudanca = _pedir_devolucao(db, atualizada, pela_asaf, id_usuario)
        _encerrar_cobranca(db, atualizada)

    promovida = None
    if ocupava and not vai_ocupar:
        liberar_vaga(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
        promovida = promover_proximo_da_espera(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
    return mudanca, promovida


def _cobrar_quem_ocupou_a_vaga(db: Session, inscricao: Inscricao) -> None:
    from app.services import cobranca_evento  # import local: aquele módulo importa este

    evento = servico_status_do_evento.evento_do_contexto(db, inscricao.contexto_tipo, inscricao.id_contexto)
    if evento is not None:
        cobranca_evento.cobrar_inscricao(db, evento=evento, inscricao=inscricao)


def _passar_cobranca_adiante(db: Session, inscricao: Inscricao) -> None:
    from app.services import cobranca_evento

    cobranca_evento.passar_cobranca_adiante(db, inscricao)


def _encerrar_cobranca(db: Session, inscricao: Inscricao) -> None:
    from app.services import cobranca_evento

    cobranca_evento.encerrar_cobranca_da_inscricao(db, inscricao)


def _atualizar_situacao_do_associado(db: Session, inscricao: Inscricao) -> None:
    from app.services import cobranca_evento

    cobranca_evento.atualizar_situacao_dos_associados(db, [inscricao])


def _titulo_da_cobranca(db: Session, inscricao: Inscricao) -> Optional[TituloFinanceiro]:
    if inscricao.id_titulo_cobranca is None:
        return None
    return db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == inscricao.id_titulo_cobranca).first()


def promover_proximo_da_espera(db: Session, *, contexto_tipo: str, id_contexto: int, categoria_cota: Optional[str]) -> Optional[Inscricao]:
    """Promove o próximo da lista de espera (FIFO por `data_inscricao`) pra uma vaga que acabou
    de abrir NA MESMA categoria/bucket (`categoria_cota` igual - nunca promove alguém de uma
    categoria pra vaga liberada de outra). Não grava nem avisa: quem chama grava tudo junto e depois
    usa `_avisar_quem_foi_chamado`."""
    if not servico_status_do_evento.evento_em_andamento_normal(db, contexto_tipo, id_contexto):
        return None  # v5.5d - evento cancelado, adiado ou realizado: a vaga que abre não chama ninguém da fila
    evento = servico_status_do_evento.evento_do_contexto(db, contexto_tipo, id_contexto)
    if evento is not None and servico_status_do_evento.evento_ja_aconteceu(evento):
        return None  # o evento já aconteceu: ninguém é chamado (nem cobrado) para ele
    proximo = (
        db.query(Inscricao)
        .filter(
            Inscricao.contexto_tipo == contexto_tipo, Inscricao.id_contexto == id_contexto,
            Inscricao.status == LISTA_DE_ESPERA, Inscricao.categoria_cota == categoria_cota,
        )
        .order_by(Inscricao.data_inscricao)
        .first()
    )
    if proximo is None:
        return None

    categoria = proximo.categoria_cota or categoria_da_pessoa(db, id_pessoa=proximo.id_pessoa)  # a da fila em que ele entrou
    conseguiu, _ = reservar_vaga(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria=categoria)
    if not conseguiu:
        return None  # não devia acontecer (uma vaga acabou de ser liberada) - nunca assume, só confirma

    prazo_horas = int(obter_configuracao(db, "PRAZO_CONFIRMACAO_LISTA_ESPERA_HORAS", "24") or "24")
    proximo.status = PRE_INSCRITO
    proximo.prazo_confirmacao = datetime.utcnow() + timedelta(hours=prazo_horas)
    db.flush()
    _cobrar_quem_ocupou_a_vaga(db, proximo)
    return proximo


def _avisar_quem_foi_chamado(db: Session, proximo: Optional[Inscricao]) -> None:
    if proximo is None:
        return
    try:
        pessoa = db.query(Pessoa).filter(Pessoa.id_pessoa == proximo.id_pessoa).first()
        cobranca = _titulo_da_cobranca(db, proximo)
        linha_do_valor = f"O valor da inscrição é {reais(cobranca.saldo_devedor)}.\n\n" if cobranca is not None and cobranca.saldo_devedor > 0 else ""
        if proximo.token_cancelamento:
            como_responder = (
                f"Para confirmar, acesse: {link_para_confirmar_inscricao(db, proximo.token_cancelamento)}\n"
                f"Se não puder ir, cancele em: {link_para_cancelar_inscricao(db, proximo.token_cancelamento)}"
            )
        else:  # inscrito pelo sistema ou pela secretaria: não tem link
            como_responder = "Para confirmar, ou para avisar que não pode ir, fale com a secretaria da ASAF."
        if pessoa and pessoa.email_contato:
            notificacoes.enviar_email(
                pessoa.email_contato, assunto="Uma vaga abriu para você!",
                corpo_texto=(
                    f"Uma vaga abriu na inscrição em que você estava na lista de espera.\n\n"
                    f"Você tem até {dia_e_hora_em_belem(proximo.prazo_confirmacao)} ({ROTULO_DO_FUSO}) para confirmar - depois disso a vaga passa para o próximo da fila.\n\n"
                    f"{linha_do_valor}"
                    f"{como_responder}"
                ),
            )
    except Exception:
        pass  # e-mail é conveniência, nunca trava a promoção em si (mesma decisão da v4.6)


def promover_a_espera_apos_mudar_o_limite(db: Session, *, id_evento: int) -> int:
    """v5.5d - a secretaria aumentou o limite de vagas do evento (ou tirou o limite): quem estava na lista de espera é chamado, na ordem, até encher de novo. Sem isto, quem se
    inscrevesse DEPOIS passava na frente da fila. Com cota por categoria configurada, o limite do evento não manda (a cota é quem controla): nada a fazer aqui. Devolve quantos
    foram chamados."""
    if _existe_alguma_cota(db, contexto_tipo="Evento", id_contexto=id_evento):
        return 0
    chamados = []
    with tudo_ou_nada(db):
        servico_status_do_evento.travar_evento(db, "Evento", id_evento)
        while (chamado := promover_proximo_da_espera(db, contexto_tipo="Evento", id_contexto=id_evento, categoria_cota=None)) is not None:
            chamados.append(chamado)
    for chamado in chamados:
        _avisar_quem_foi_chamado(db, chamado)
    return len(chamados)


def _reembolsar_inscricao_se_devido(
    db: Session, *, inscricao: Inscricao, contexto_tipo: str, id_contexto: int, pela_asaf: bool = False, id_usuario: Optional[int] = None,
):
    """v4.9 - reembolso da cobrança de inscrição (quando havia uma - ver
    app/services/cobranca_evento.py) no cancelamento, pelo link ou pelo painel. Nunca estorna o título original
    (o dinheiro realmente entrou) - gera um título 'A Pagar' novo (ver
    app/services/reembolso_cancelamento.py), pago pelo mesmo POST /baixar-titulo/ de sempre."""
    if not inscricao.id_titulo_cobranca:
        return None
    from datetime import datetime

    from app.models.eventos import Evento, SessaoEvento
    from app.models.financeiro import TituloFinanceiro
    from app.services import reembolso_cancelamento

    if contexto_tipo == "SessaoEvento":
        sessao = db.query(SessaoEvento).filter(SessaoEvento.id_sessao == id_contexto).first()
        evento = db.query(Evento).filter(Evento.id_evento == sessao.id_evento).first() if sessao else None
    else:
        evento = db.query(Evento).filter(Evento.id_evento == id_contexto).first()
    if not evento:
        return None

    titulo_original = db.query(TituloFinanceiro).filter(TituloFinanceiro.id_titulo == inscricao.id_titulo_cobranca).first()
    if not titulo_original:
        return None

    horas_ate_evento = (evento.data_hora_inicio - datetime.utcnow()).total_seconds() / 3600
    percentual = reembolso_cancelamento.calcular_percentual_reembolso(
        db, horas_ate_evento=horas_ate_evento, prazo_horas=evento.prazo_cancelamento_horas,
        percentual_override=evento.percentual_reembolso_cancelamento,
    )
    if pela_asaf or evento.status == STATUS_EVENTO_CANCELADO:
        percentual = Decimal("100")  # v5.5d - quem cancelou foi a ASAF: a pessoa recebe tudo de volta, sem a taxa de quem desiste
    elif (
        (remarcado_em := servico_status_do_evento.remarcado_em(db, evento)) is not None and inscricao.data_inscricao < remarcado_em
        and not servico_status_do_evento.encerrado_para_o_inscrito(evento)
    ):
        percentual = Decimal("100")  # a ASAF mudou a data depois da inscrição: quem não puder ir recebe tudo (decisão do Presidente, 30/12/2026)
    return reembolso_cancelamento.gerar_reembolso(
        db, titulo_original=titulo_original, percentual=percentual,
        motivo=f"cancelamento da inscrição em '{evento.titulo}'", id_usuario=id_usuario,
    )


def cancelar_e_promover_por_token(db: Session, *, token_cancelamento: str) -> tuple[Inscricao, Optional["TituloFinanceiro"]]:
    """Autocancelamento (v4.6) agora libera a vaga de verdade e promove o próximo da fila."""
    promovida = None
    with tudo_ou_nada(db):
        cancelada, titulo_reembolso, promovida = _cancelar_na_mesma_operacao(db, token_cancelamento=token_cancelamento)
    _atualizar_situacao_do_associado(db, cancelada)
    _avisar_quem_foi_chamado(db, promovida)
    return cancelada, titulo_reembolso


def _cancelar_na_mesma_operacao(db: Session, *, token_cancelamento: str) -> tuple[Inscricao, Optional["TituloFinanceiro"], Optional[Inscricao]]:
    contexto = db.query(Inscricao.contexto_tipo, Inscricao.id_contexto).filter(Inscricao.token_cancelamento == token_cancelamento).first()
    if contexto is None:
        raise HTTPException(status_code=404, detail="Link de cancelamento inválido.")
    evento = servico_status_do_evento.travar_evento(db, *contexto)
    if evento is not None and servico_status_do_evento.encerrado_para_o_inscrito(evento):
        raise HTTPException(status_code=400, detail="Este evento já aconteceu: a inscrição não pode mais ser cancelada por este link. Se precisar, fale com a secretaria da ASAF.")
    alvo = db.query(Inscricao).filter(Inscricao.token_cancelamento == token_cancelamento).populate_existing().one()
    status_anterior, contexto_tipo, id_contexto, categoria_cota = alvo.status, alvo.contexto_tipo, alvo.id_contexto, alvo.categoria_cota

    # primeiro o cancelamento (quem já estava cancelado para aqui); quem pagou recebe de volta mesmo que tenha ido para a lista de espera
    cancelada = servico_inscricao.cancelar_por_token(db, token_cancelamento=token_cancelamento, gravar=False)
    _passar_cobranca_adiante(db, cancelada)
    titulo_reembolso = _reembolsar_inscricao_se_devido(db, inscricao=cancelada, contexto_tipo=contexto_tipo, id_contexto=id_contexto)
    _encerrar_cobranca(db, cancelada)

    promovida = None
    if status_anterior in (PRE_INSCRITO, CONFIRMADO):
        liberar_vaga(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
        promovida = promover_proximo_da_espera(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
    return cancelada, titulo_reembolso, promovida


def expirar_promocoes_vencidas(db: Session) -> list[dict]:
    """Quem foi promovido da lista de espera e não confirmou até `prazo_confirmacao` perde a
    vaga pro próximo da fila - chamado periodicamente (ver scripts/expirar_promocoes_vagas.py e
    o workflow agendado), nunca só quando alguém abre a tela por acaso."""
    agora = datetime.utcnow()
    prazo_vencido = (Inscricao.status == PRE_INSCRITO, Inscricao.prazo_confirmacao.isnot(None), Inscricao.prazo_confirmacao < agora)
    vencidas = db.query(Inscricao.id_inscricao, Inscricao.contexto_tipo, Inscricao.id_contexto).filter(*prazo_vencido).all()

    resultado = []
    for id_inscricao, contexto_tipo, id_contexto in vencidas:
        if not servico_status_do_evento.evento_em_andamento_normal(db, contexto_tipo, id_contexto):
            continue  # v5.5d - evento parado (adiado, cancelado, realizado): o prazo de confirmação não vence
        with tudo_ou_nada(db):
            servico_status_do_evento.travar_evento(db, contexto_tipo, id_contexto)
            insc = db.query(Inscricao).filter(Inscricao.id_inscricao == id_inscricao, *prazo_vencido).populate_existing().first()
            if insc is None:
                continue  # confirmou (ou desistiu) enquanto a rotina rodava
            categoria_cota = insc.categoria_cota
            insc.prazo_confirmacao = None
            cobranca = reembolso_cancelamento.travar_titulo(db, insc.id_titulo_cobranca)
            if cobranca is not None and reembolso_cancelamento.valor_pago(db, cobranca) > 0 and reembolso_cancelamento.devolucao_de(db, cobranca) is None:
                continue  # pagou a inscrição: a vaga é dele, mesmo sem ter aberto o link para confirmar
            servico_inscricao.alterar_status(db, id_inscricao=id_inscricao, novo_status=CANCELADO, gravar=False)
            _passar_cobranca_adiante(db, insc)
            _encerrar_cobranca(db, insc)
            liberar_vaga(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
            promovido = promover_proximo_da_espera(db, contexto_tipo=contexto_tipo, id_contexto=id_contexto, categoria_cota=categoria_cota)
        _atualizar_situacao_do_associado(db, insc)
        _avisar_quem_foi_chamado(db, promovido)
        resultado.append({"id_inscricao": id_inscricao, "id_promovido": promovido.id_inscricao if promovido else None})
    return resultado
