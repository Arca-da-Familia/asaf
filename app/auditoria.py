"""Registro de auditoria - v0.1 do plano (base para LGPD/FASE 7 e segregação de
funções do Financeiro/FASE 3)."""
import json
from typing import Optional

from sqlalchemy.orm import Session

from app.classificacao_de_dados import mascarar_para_auditoria
from app.models.core import AuditLog, Usuario


def _serializar(dados) -> Optional[str]:
    if dados is None:
        return None
    if isinstance(dados, str):
        return dados
    try:
        return json.dumps(dados, default=str, ensure_ascii=False)
    except TypeError:
        return str(dados)


def registrar_auditoria(
    db: Session,
    usuario: Optional[Usuario],
    tabela_afetada: str,
    acao: str,
    id_registro_afetado: Optional[int] = None,
    dados_antes=None,
    dados_depois=None,
    ip_origem: Optional[str] = None,
    confirmar: bool = True,
):
    # v7.0b: o valor de coluna sensível, e o de coluna pessoal de tabela que pode ter dado de criança, não entra no "antes e depois" (a Auditoria fica 10 anos
    # inteira: v7.1d, app/services/retencao_participacao.py::auditoria); fica a chave, para se saber o que mudou. Ver app/classificacao_de_dados.py.
    # v9.6d: `confirmar=False` só acrescenta a entrada à transação aberta, e quem chama confirma tudo junto (lançar e dar a baixa numa transação só: se
    # qualquer parte falhar, nem o dinheiro nem o registro na Auditoria ficam gravados pela metade).
    entrada = AuditLog(
        id_usuario=usuario.id_usuario if usuario else None,
        tabela_afetada=tabela_afetada,
        id_registro_afetado=id_registro_afetado,
        acao=acao,
        dados_antes=_serializar(mascarar_para_auditoria(tabela_afetada, dados_antes)),
        dados_depois=_serializar(mascarar_para_auditoria(tabela_afetada, dados_depois)),
        ip_origem=ip_origem,
    )
    db.add(entrada)
    if confirmar:
        db.commit()
