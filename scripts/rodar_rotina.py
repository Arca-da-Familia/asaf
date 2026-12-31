"""Uma rotina automática inteira: roda os roteiros dela em ordem, cada um independente do outro. É o que as tarefas agendadas do Azure (infra/rotinas.bicep) executam,
com a imagem da API; os fluxos .github/workflows/tarefa-*.yml fazem o mesmo à mão (tests/test_rotinas_no_azure.py confere que as listas são iguais).

Se algum roteiro falhar: os outros rodam assim mesmo, o aviso de falha sai (sino do Financeiro e e-mail ao Presidente) e o código de saída é 1. A última linha diz como
terminou; o alerta do Azure (infra/rotinas-acessos.bicep) avisa quando a linha "terminou: ..., certo" deixa de aparecer, o que pega também a tarefa que nem começou.

Uso: `python -m scripts.rodar_rotina <avisos|lembretes|eventos|mensal>` a partir da raiz, com as variáveis que os roteiros pedem no ambiente."""
import importlib
import importlib.util
import logging
import sys

import app.database  # noqa: F401 - liga o registro seguro (ASAF_REGISTRO_SEGURO) antes do primeiro erro

LOG = logging.getLogger("rotina")
AVISO_DE_FALHA = "avisar_falha_de_rotina"

ROTINAS = {
    "avisos": (
        "expirar_promocoes_vagas", "avisar_prazos_de_atendimento", "apagar_fotos_da_diretoria_vencidas", "expirar_intencoes_de_doacao", "aplicar_retencao_de_dados",
        "avisar_fim_de_experiencia", "publicar_avisos_agendados", "enviar_emails_de_avisos",
    ),
    "lembretes": ("enviar_lembretes_de_mensalidade", "conferir_cobranca_do_mes"),
    "eventos": ("fechar_eventos_encerrados",),
    "mensal": ("tarefa_mensal_financeiro",),
}


def importar(modulo: str):
    return importlib.import_module(modulo)


def tem_aviso_de_falha() -> bool:
    return importlib.util.find_spec(f"scripts.{AVISO_DE_FALHA}") is not None


def _rodar(roteiro: str, *argumentos: str) -> bool:
    try:
        return importar(f"scripts.{roteiro}").main(*argumentos) == 0
    except (Exception, SystemExit):  # noqa: BLE001 - a falha de um roteiro não impede os outros; o registro seguro tira a mensagem do erro
        LOG.exception("%s: falhou", roteiro)
        return False


def main(rotina: str) -> int:
    if rotina not in ROTINAS:
        print(f"[rotina] desconhecida: use {', '.join(ROTINAS)}")
        return 1
    falharam = [roteiro for roteiro in ROTINAS[rotina] if not _rodar(roteiro)]
    if falharam and tem_aviso_de_falha():
        _rodar(AVISO_DE_FALHA, rotina)
    print(f"[rotina] terminou: {rotina}, " + (f"com falha em {', '.join(falharam)}" if falharam else "certo"), flush=True)
    return 1 if falharam else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
