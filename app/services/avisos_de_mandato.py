"""Avisos no sino antes de um mandato acabar (resposta do Presidente, 30/12/2026: avisar antes, para os mandatos nunca vencerem sem a nova Diretoria
registrada). Também cuida do prazo do pedido de troca do Presidente (ver `troca_da_presidencia.rotina`). Vão para toda a Diretoria Executiva em exercício, uma vez em cada marco, enquanto o cargo não tiver quem suceda já registrado. Só no sino, sem
e-mail. Rotina do sistema (scripts/avisar_mandatos_vencendo.py), que pode rodar muitas vezes ao dia ou ficar dias parada."""
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.models.associados import Associado
from app.models.core import Catalogo, OpcaoCatalogo, Usuario
from app.models.mandatos import Mandato
from app.models.notificacoes_painel import NotificacaoPainel
from app.security import usuario_tem_permissao
from app.services import troca_da_presidencia
from app.services.fuso import comeco_do_dia_em_belem
from app.services.mandatos import contas_da_diretoria, mandatos_vencendo, pode_registrar_mandatos, vagas_do_cargo
from app.services.notificacoes_painel import notificar, usuarios_com_permissao

MARCOS_EM_DIAS = (90, 30, 7, 1)


def _tem_sucessor(db: Session, mandato: Mandato) -> bool:
    """No dia seguinte ao fim, as vagas do cargo já estão todas ocupadas por mandatos registrados?"""
    depois = comeco_do_dia_em_belem(mandato.data_fim_previsto.date() + timedelta(days=1))
    do_cargo = db.query(Mandato).filter(Mandato.orgao_codigo == mandato.orgao_codigo, Mandato.cargo_codigo == mandato.cargo_codigo).all()
    return sum(m.vigente(depois) for m in do_cargo) >= vagas_do_cargo(db, mandato.orgao_codigo, mandato.cargo_codigo)


def _quem_e_avisado(db: Session, agora: datetime) -> list[int]:
    """A Diretoria Executiva em exercício com conta ativa; se ninguém dela entra no sistema, quem gerencia os acessos."""
    return sorted(contas_da_diretoria(db, agora)) or usuarios_com_permissao(db, "gerenciar_acesso")


def notificar_sobre_mandato(db: Session, contas: Iterable[int], *, tipo: str, titulo: str, texto: str) -> int:
    """O sino, com o link da tela de Mandatos só para quem a abre. Não faz commit."""
    contas = [db.get(Usuario, i) for i in contas]
    abrem = {u.id_usuario for u in contas if usuario_tem_permissao(db, u, "governanca") or pode_registrar_mandatos(db, u)}
    return sum(
        notificar(db, [u.id_usuario], tipo=tipo, titulo=titulo, texto=texto, link="/governanca/mandatos" if u.id_usuario in abrem else None) for u in contas
    )


def avisar(db: Session, agora: Optional[datetime] = None) -> int:
    """Devolve quantos avisos criou. Faz commit."""
    agora = agora or datetime.utcnow()
    da_troca = troca_da_presidencia.rotina(db, agora)
    vencendo = [v for v in mandatos_vencendo(db, MARCOS_EM_DIAS[0], agora) if not _tem_sucessor(db, v["mandato"])]
    if not vencendo:
        return da_troca
    cargos = dict(
        db.query(OpcaoCatalogo.codigo, OpcaoCatalogo.rotulo).join(Catalogo, Catalogo.id_catalogo == OpcaoCatalogo.id_catalogo)
        .filter(Catalogo.chave == "titulo_cargo").all()
    )
    contas = _quem_e_avisado(db, agora)
    criados = 0
    for v in vencendo:
        mandato, dias = v["mandato"], v["dias_restantes"]
        nome = db.query(Associado).filter(Associado.id_associado == mandato.id_associado).one().nome_completo
        titulo = (f"Mandato acaba em {mandato.data_fim_previsto:%d/%m/%Y}: {cargos.get(mandato.cargo_codigo, mandato.cargo_codigo)}, {nome}")[:150]
        tipo = f"mandato_acaba_{min(m for m in MARCOS_EM_DIAS if dias <= m)}"
        falta = "Hoje é o último dia" if dias == 0 else "Falta 1 dia" if dias == 1 else f"Faltam {dias} dias"
        ja_avisados = {i for (i,) in db.query(NotificacaoPainel.id_usuario).filter(NotificacaoPainel.tipo == tipo, NotificacaoPainel.titulo == titulo).all()}
        criados += notificar_sobre_mandato(
            db, [c for c in contas if c not in ja_avisados], tipo=tipo, titulo=titulo,
            texto=f"{falta}, e ninguém está registrado para depois. Façam a eleição e registrem a nova posse antes desse dia: ela pode ser registrada já, com a "
                  "data marcada.",
        )
    db.commit()
    return da_troca + criados
