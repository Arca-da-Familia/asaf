"""A rotina automática que falha avisa quem precisa saber (decisão do Presidente, 30/12/2026): no sino de quem opera o Financeiro e por e-mail ao Presidente em exercício. Um aviso por
rotina e por dia (a de 15 minutos não pode encher a caixa de ninguém), marcado na Auditoria. O texto não leva nome de associado nem a mensagem do erro: ela pode trazer dado pessoal."""
import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.auditoria import registrar_auditoria
from app.models.associados import Associado
from app.models.core import AuditLog
from app.services import comunicacao, encarregado, envio_de_avisos, notificacoes, notificacoes_painel
from app.services.fuso import para_belem

LOG = logging.getLogger("asaf.falha_de_rotina")

ACAO = "ROTINA_FALHOU"
# a rotina (o argumento que o pipeline passa) -> (o nome que a pessoa lê, o que pode ter ficado sem fazer)
ROTINAS = {
    "mensal": ("Cobrança do mês", "A cobrança do mês ou as contas a pagar recorrentes podem não ter saído para todos. Confira em Financeiro, Gerar cobranças."),
    "lembretes": ("Lembretes de pagamento", "Os lembretes de pagamento de hoje podem não ter saído, ou a cobrança do mês ainda falta para alguém. Confira em Financeiro, Gerar cobranças."),
    "avisos": ("Avisos e prazos automáticos", "A lista de espera dos eventos, os avisos do mural e os prazos automáticos podem estar atrasados."),
    "eventos": ("Fechamento financeiro dos eventos", "Os eventos que já acabaram podem ter ficado sem o fechamento financeiro."),
}


def avisar(db: Session, rotina: str, agora: Optional[datetime] = None) -> dict:
    """Devolve {"ja_avisado", "no_sino", "email"}; `email` é enviado, sem_email ou falhou. O sino é gravado antes do e-mail: um não depende do outro."""
    agora = agora or datetime.utcnow()
    nome, consequencia = ROTINAS[rotina]
    momento = para_belem(agora)
    marca = f'"rotina": "{rotina}", "dia": "{momento.date().isoformat()}"'
    if db.query(AuditLog.id_log).filter(AuditLog.acao == ACAO, AuditLog.dados_depois.contains(marca)).first():
        return {"ja_avisado": True, "no_sino": 0, "email": None}

    titulo = f"Falha na rotina automática: {nome}"
    texto = f"Ela falhou em {momento:%d/%m/%Y às %H:%M}. {consequencia} Se a falha continuar amanhã, chegará outro aviso."
    no_sino = notificacoes_painel.notificar(
        db, notificacoes_painel.usuarios_que_podem(db, "financeiro"), tipo="rotina_falhou", titulo=titulo, texto=texto, link="/financeiro",
    )
    registrar_auditoria(db, None, "rotinas", ACAO, dados_depois={"rotina": rotina, "dia": momento.date().isoformat(), "no_sino": no_sino})

    presidente, _ = encarregado.quem_e_hoje(db, agora)
    email = comunicacao.email_valido(db.get(Associado, presidente["id_associado"]).email_contato) if presidente else None
    if not email:
        return {"ja_avisado": False, "no_sino": no_sino, "email": "sem_email"}
    try:
        notificacoes.enviar_email(email, titulo, f"Olá, Presidente,\n\n{titulo}.\n\n{texto}\n\nEste é um aviso automático do sistema da ASAF.\n")
    except Exception as erro:  # noqa: BLE001 - o sino já foi gravado; o registro do GitHub (público) leva só o motivo, sem o endereço
        LOG.warning("o e-mail da falha da rotina %s não saiu: %s", rotina, envio_de_avisos.motivo_legivel(erro, envio_de_avisos.classificar(erro)))
        return {"ja_avisado": False, "no_sino": no_sino, "email": "falhou"}
    return {"ja_avisado": False, "no_sino": no_sino, "email": "enviado"}
