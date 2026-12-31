"""v6.2a (FASE 6) - rotina periódica (GitHub Actions agendado, ver .github/workflows/tarefa-eventos-vagas.yml): envia por e-mail, em lotes, os avisos do mural que quem publicou
marcou "também por e-mail" (ver app/services/envio_de_avisos.py: teto diário e por rodada, uma conexão por rodada, falha passageira volta para a fila). Roda como SISTEMA, direto
contra o banco, com os segredos SMTP_* no ambiente.

Sai com 1 quando não consegue conectar ao servidor de e-mail ou quando ele recusa o REMETENTE (configuração: quem roda precisa saber); recusa de um endereço é registrada no
aviso e não derruba a rodada.

Uso: `python scripts/enviar_emails_de_avisos.py` a partir da raiz do repositório, com `DATABASE_URL`, `SMTP_*` e `JWT_SECRET` no ambiente (o link de descadastro de cada
e-mail é assinado com ele: sem ele o roteiro sai com 1 antes de pegar qualquer entrega)."""
import sys

from app import security
from app.database import SessaoLocal
from app.services import envio_de_avisos
from app.uma_rodada_por_vez import uma_rodada_por_vez
from scripts import conferir_link_de_descadastro


@uma_rodada_por_vez
def main() -> int:
    if not security.JWT_SECRET:
        print("[enviar-emails-de-avisos] JWT_SECRET ausente no ambiente: nada foi enviado")
        return 1
    if motivo := conferir_link_de_descadastro.motivo_para_nao_enviar():
        print(f"::error::[enviar-emails-de-avisos] {motivo}: nenhum e-mail foi enviado")
        return 1
    db = SessaoLocal()
    try:
        resultado = envio_de_avisos.enviar_pendentes(db)
        print(f"[enviar-emails-de-avisos] {resultado}")
        return 1 if resultado.get("erro_de_conexao") else 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
