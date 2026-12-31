"""A posse e o encerramento de mandato (v2.1, v9.6t), usados pela tela de Mandatos, pela Ata e pela troca do Presidente: quem pode, a posse, a de quem
assume a Presidência e as linhas da Auditoria. Nada aqui grava em definitivo sozinho, a não ser a Auditoria: quem chama grava tudo de uma vez."""
import calendar
from datetime import datetime
from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo
from app.models.mandatos import Mandato
from app.schemas.mandatos import MandatoCriar, QuemAssumeAPresidencia
from app.services.estatuto import obter_regra_vigente
from app.services.fuso import dia_em_belem, hoje_em_belem
from app.services.mandatos import (
    ATO_DO_INTERINO,
    ORGAO_CONSELHO_FISCAL,
    ORGAO_DIRETORIA,
    ORGAO_DO_CARGO,
    PRESIDENTE,
    REGISTRADORES,
    VICE_PRESIDENTES,
    cargo_e_do_orgao,
    e_a_propria_pessoa,
    em_exercicio_na_diretoria,
    esperar_a_vez_nos_mandatos,
    mandatos_que_ocupam_a_vaga,
    pode_registrar_mandatos,
    so_registra_quem_nao_tem_acesso,
    sucessao_no_mesmo_dia,
    vagas_do_cargo,
)


def _validar_codigo_catalogo(db: Session, chave_catalogo: str, codigo: str) -> None:
    catalogo = db.query(Catalogo).filter(Catalogo.chave == chave_catalogo).first()
    opcao = (
        db.query(OpcaoCatalogo).filter(
            OpcaoCatalogo.id_catalogo == catalogo.id_catalogo if catalogo else -1,
            OpcaoCatalogo.codigo == codigo, OpcaoCatalogo.ativo.is_(True),
        ).first()
        if catalogo else None
    )
    if not opcao:
        raise HTTPException(status_code=400, detail=f"Código '{codigo}' não existe (ou está inativo) no catálogo '{chave_catalogo}'.")


def serializar_mandato(m: Mandato, le_a_declaracao: bool = False) -> dict:
    """`le_a_declaracao`: quem recebe pode ler o texto da renúncia? Só a essa pessoa se diz que ele existe."""
    return {
        "id_mandato": m.id_mandato, "id_associado": m.id_associado, "orgao_codigo": m.orgao_codigo,
        "cargo_codigo": m.cargo_codigo, "data_inicio": m.data_inicio, "data_fim_previsto": m.data_fim_previsto,
        "data_fim_efetivo": m.data_fim_efetivo, "motivo_encerramento": m.motivo_encerramento,
        "ato_origem": m.ato_origem, "vigente": m.vigente(), "tem_declaracao_de_renuncia": le_a_declaracao and m.declaracao_de_renuncia is not None,
    }


RECUSA_DE_QUEM_NAO_REGISTRA = (
    "Só o Presidente ou o 1º Secretário em exercício registra ou encerra mandatos (o 2º Secretário, quando não há 1º Secretário em exercício)."
)
RECUSA_DO_PROPRIO_MANDATO = (
    "Ninguém registra o próprio mandato: o Presidente registra o do 1º Secretário, e o 1º Secretário registra o do Presidente."
)


def exigir_quem_registra_mandatos(db: Session, usuario) -> None:
    """v9.6t - entra na fila dos mandatos e SÓ ENTÃO confere quem é (o cargo de quem espera pode ter acabado de se encerrar). Vem antes de se procurar
    o mandato ou o associado: a recusa é igual para o que existe e o que não existe."""
    esperar_a_vez_nos_mandatos(db)
    if not pode_registrar_mandatos(db, usuario):
        raise HTTPException(status_code=403, detail=RECUSA_DE_QUEM_NAO_REGISTRA)


def prazo_do_mandato(db: Session, dados: MandatoCriar) -> tuple[datetime, datetime]:
    data_inicio = datetime.combine(dados.data_inicio, datetime.min.time())
    if dados.data_fim_previsto:
        return data_inicio, datetime.combine(dados.data_fim_previsto, datetime.min.time())
    anos = int(obter_regra_vigente(db, "DURACAO_MANDATO_ANOS", "4") or "4")
    ano_fim = data_inicio.year + anos
    # posse em 29/02 e fim num ano que não é bissexto: termina em 28/02 (antes dava erro 500)
    dia_fim = 28 if data_inicio.month == 2 and data_inicio.day == 29 and not calendar.isleap(ano_fim) else data_inicio.day
    return data_inicio, datetime(ano_fim, data_inicio.month, dia_fim)


def dar_posse(db: Session, usuario, dados: MandatoCriar) -> Mandato:
    """Registra o mandato SEM gravar em definitivo: quem chama já passou por `exigir_quem_registra_mandatos` e grava tudo de uma vez."""
    if not db.query(Associado).filter(Associado.id_associado == dados.id_associado).first():
        raise HTTPException(status_code=404, detail="Associado não encontrado.")
    if e_a_propria_pessoa(db, usuario, dados.id_associado):
        raise HTTPException(status_code=403, detail=RECUSA_DO_PROPRIO_MANDATO)
    _validar_codigo_catalogo(db, "orgao_direcao", dados.orgao_codigo)
    _validar_codigo_catalogo(db, "titulo_cargo", dados.cargo_codigo)
    if not cargo_e_do_orgao(dados.orgao_codigo, dados.cargo_codigo):
        orgao = "Conselho Fiscal" if ORGAO_DO_CARGO[dados.cargo_codigo] == ORGAO_CONSELHO_FISCAL else "Diretoria Executiva"
        raise HTTPException(status_code=400, detail=f"Este cargo é do órgão {orgao} (Estatuto, arts. 19 e 24): escolha esse órgão.")

    data_inicio, data_fim_previsto = prazo_do_mandato(db, dados)
    if data_fim_previsto <= data_inicio:
        raise HTTPException(status_code=400, detail="Data de fim previsto deve ser depois do início.")

    # Um titular por cargo (Art. 19) e três conselheiros fiscais (Art. 24): sem isso, dois Presidentes somavam as permissões do cargo.
    ocupantes = mandatos_que_ocupam_a_vaga(db, dados.orgao_codigo, dados.cargo_codigo, data_inicio.date(), data_fim_previsto.date())
    vagas = vagas_do_cargo(db, dados.orgao_codigo, dados.cargo_codigo)
    saem, entram = sucessao_no_mesmo_dia(ocupantes, dados.id_associado, data_inicio.date(), data_fim_previsto.date(), vagas)
    ocupantes = [m for m in ocupantes if m not in saem and m not in entram]
    if any(m.id_associado == dados.id_associado for m in ocupantes):
        raise HTTPException(status_code=409, detail="Este associado já tem mandato neste cargo no período.")
    if len(ocupantes) >= vagas:
        raise HTTPException(
            status_code=409,
            detail=(
                f"O cargo já está ocupado no período ({len(ocupantes)} de {vagas} vaga(s)): encerre o mandato atual "
                "(renúncia, destituição ou impedimento) antes de dar posse a outra pessoa."
                + (" Na Presidência, quem assume é informado no próprio encerramento." if dados.cargo_codigo == PRESIDENTE else "")
            ),
        )

    mandato = Mandato(
        id_associado=dados.id_associado, orgao_codigo=dados.orgao_codigo, cargo_codigo=dados.cargo_codigo,
        data_inicio=data_inicio, data_fim_previsto=data_fim_previsto, ato_origem=dados.ato_origem,
        id_usuario_criacao=usuario.id_usuario,
    )
    db.add(mandato)
    # quem sai deixa de valer no instante em que o novo começa: à meia-noite do dia da posse ou, se ela é registrada no próprio dia, agora
    for sai in saem:
        sai.data_fim_efetivo = datetime.utcnow() if dados.data_inicio == hoje_em_belem() else mandato.comeca_em
    if entram:
        mandato.data_fim_efetivo = entram[0].comeca_em
    db.flush()
    return mandato


def exigir_quem_registre_com_acesso(db: Session, *novos: Mandato) -> None:
    """Depois da posse ou do encerramento, e ANTES de gravar em definitivo: alguém que registra mandatos precisa conseguir entrar no sistema, agora e
    no dia em que começar o mandato novo de um cargo que registra. Senão, desfaz tudo e diz o que fazer antes."""
    agora = datetime.utcnow()
    comecos = {max(agora, m.comeca_em) for m in novos if m.orgao_codigo == ORGAO_DIRETORIA and m.cargo_codigo in REGISTRADORES}
    for momento in sorted({agora, *comecos}):
        if so_registra_quem_nao_tem_acesso(db, momento):
            db.rollback()
            raise HTTPException(status_code=400, detail=(
                f"Nada foi gravado: a partir de {dia_em_belem(momento)}, só registraria mandatos quem não tem acesso ao sistema (sem conta ou com a conta "
                "desativada), e ninguém mais poderia registrar. Antes, em Associados, use \"Conceder acesso\" (sem conta) ou \"Readmitir associado\" (desligado)."
            ))


def auditar_posse(db: Session, usuario, mandato: Mandato, request: Request, **mais) -> None:
    # v2.1 - "toda concessão/revogação vai para AuditLog": a concessão automática de permissão
    # pelo cargo (ver app.security.usuario_tem_permissao) é computada na leitura, sem evento
    # discreto no vencimento natural - o que É auditável e registrado aqui é a decisão humana que
    # criou o mandato (e, portanto, concedeu a permissão do cargo a partir de agora).
    terminam = [i for (i,) in db.query(Mandato.id_mandato).filter(
        Mandato.orgao_codigo == mandato.orgao_codigo, Mandato.cargo_codigo == mandato.cargo_codigo, Mandato.data_fim_previsto == mandato.data_inicio,
        Mandato.data_fim_efetivo.isnot(None), Mandato.motivo_encerramento.is_(None),
    ).order_by(Mandato.id_mandato).all()]
    if terminam:
        mais["mandatos_que_terminam_com_a_posse"] = terminam
    registrar_auditoria(
        db, usuario, "mandatos", "CREATE", id_registro_afetado=mandato.id_mandato,
        dados_depois={"id_associado": mandato.id_associado, "cargo_codigo": mandato.cargo_codigo, "orgao_codigo": mandato.orgao_codigo, **mais},
        ip_origem=request.client.host if request.client else None,
    )


def marcar_o_fim(db: Session, mandato: Mandato, motivo: str, referencia_ato: Optional[str]) -> None:
    """Encerra sem gravar em definitivo: qualquer recusa daqui para a frente desfaz."""
    mandato.data_fim_efetivo = datetime.utcnow()
    mandato.motivo_encerramento = motivo
    if referencia_ato:
        mandato.ato_origem = referencia_ato
    db.flush()


def dar_posse_a_quem_assume(db: Session, usuario, sai: Mandato, quem: QuemAssumeAPresidencia, referencia_ato: Optional[str]) -> Mandato:
    """Decisão do Presidente (25/11/2026): a Presidência nunca fica vaga. Quem assume é o novo eleito ou um Vice-Presidente em exercício, interino
    (Estatuto, art. 21, parágrafo único), e a posse entra na MESMA transação do encerramento."""
    if quem.id_associado == sai.id_associado:
        raise HTTPException(status_code=400, detail="Quem deixa a Presidência não pode ser quem assume no mesmo ato.")
    ato, inicio, fim = referencia_ato, hoje_em_belem(sai.data_fim_efetivo), quem.data_fim_previsto
    if quem.forma == "INTERINO":
        if not any(m.id_associado == quem.id_associado for m in em_exercicio_na_diretoria(db, *VICE_PRESIDENTES)):
            raise HTTPException(status_code=400, detail="Só o 1º ou o 2º Vice-Presidente em exercício assume a Presidência interinamente (Estatuto, art. 21).")
        ato = ATO_DO_INTERINO + (f" - {referencia_ato}" if referencia_ato else "")
        if fim is None:  # até o fim do mandato de quem saiu, ou até a posse do Presidente já registrado para o período seguinte
            proximo = db.query(func.min(Mandato.data_inicio)).filter(
                Mandato.orgao_codigo == ORGAO_DIRETORIA, Mandato.cargo_codigo == PRESIDENTE, Mandato.data_inicio > datetime.combine(inicio, datetime.min.time()),
                or_(Mandato.data_fim_efetivo.is_(None), Mandato.data_fim_efetivo > Mandato.data_inicio),
            ).scalar()
            fim = min(filter(None, (sai.data_fim_previsto, proximo))).date()
            if fim <= inicio:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "O mandato do Presidente termina hoje, então o interino não teria prazo: informe o fim do mandato de quem assume, "
                        "ou registre o novo Presidente eleito."
                    ),
                )
    mandato = dar_posse(db, usuario, MandatoCriar(
        id_associado=quem.id_associado, orgao_codigo=ORGAO_DIRETORIA, cargo_codigo=PRESIDENTE, data_inicio=inicio, data_fim_previsto=fim, ato_origem=ato,
    ))
    mandato.interino = quem.forma == "INTERINO"
    return mandato
