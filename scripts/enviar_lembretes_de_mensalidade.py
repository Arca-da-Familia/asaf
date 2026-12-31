"""v6.2d (FASE 6) - tarefa diária (GitHub Actions agendado, ver .github/workflows/tarefa-diaria-lembretes.yml): os lembretes de mensalidade por e-mail, com o Pix pronto
(antes do vencimento, no dia e depois, ver app/services/lembretes.py). Até a v6.2c só rodavam no dia 1 do mês, junto com a cobrança. Roda como SISTEMA, direto contra o banco.

Sai com 1 se a rodada parou por falha da conta, da conexão de e-mail ou da configuração (sem chave Pix), ou se nada saiu porque o servidor recusou as mensagens (quem roda
precisa saber); a pausa pedida pelo servidor para a rodada sem alarme (a de amanhã recupera); recusa de um endereço só conta como falha e o lote segue.

Uso: `python scripts/enviar_lembretes_de_mensalidade.py` a partir da raiz do repositório, com `DATABASE_URL`, `SMTP_*` e `JWT_SECRET` no ambiente (o link de
descadastro de cada e-mail é assinado com ele: sem ele o roteiro sai com 1 antes do primeiro e-mail)."""
import sys

from app import security
from app.database import SessaoLocal
from app.services import lembretes
from app.uma_rodada_por_vez import uma_rodada_por_vez
from scripts import conferir_link_de_descadastro


@uma_rodada_por_vez
def main() -> int:
    if not security.JWT_SECRET:
        print("[lembretes] JWT_SECRET ausente no ambiente: nada foi enviado")
        return 1
    if motivo := conferir_link_de_descadastro.motivo_para_nao_enviar():
        print(f"::error::[lembretes] {motivo}: nenhum e-mail foi enviado")
        return 1
    db = SessaoLocal()
    try:
        resultado = lembretes.rodada_de_lembretes(db)
        print(
            f"[lembretes] enviados: {len(resultado['enviados'])}, falhas: {resultado['falhas']}, sem e-mail no cadastro: {resultado.get('sem_email', 0)}, "
            f"parou: {resultado['parou'] or 'não'}"
        )
        return 1 if lembretes.pede_alarme(resultado) else 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
