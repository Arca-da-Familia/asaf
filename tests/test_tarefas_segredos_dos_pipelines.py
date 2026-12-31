"""Frente tarefas: cada roteiro agendado recebe do pipeline as variáveis que o código dele exige. O link "não quero mais receber" dos e-mails é assinado com o
JWT_SECRET: ele é lido do cofre só dentro do passo que envia, mascarado, e sem ele nada é enviado. Os passos rodam de verdade aqui, com `az` e `python` de mentira."""
import importlib
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import security
from app.services import envio_de_avisos, falha_de_rotina, lembretes
from scripts import conferir_link_de_descadastro
from tests.test_registro_seguro import _bloco_run

RAIZ = Path(__file__).resolve().parent.parent
FLUXOS = RAIZ / ".github" / "workflows"
BASH = shutil.which("bash")
SEGREDO = "segredo-de-mentira-do-teste"

BANCO = {"DATABASE_URL", "ASAF_REGISTRO_SEGURO"}
EMAIL = {"SMTP_HOST", "SMTP_PORTA", "SMTP_USUARIO", "SMTP_SENHA", "SMTP_REMETENTE"}
ARQUIVOS = {"ARMAZENAMENTO_BLOB_URL"}
# o que cada roteiro agendado precisa; um roteiro novo num destes pipelines tem de entrar aqui
EXIGE = {
    "enviar_lembretes_de_mensalidade.py": BANCO | EMAIL | {"JWT_SECRET"},
    "enviar_emails_de_avisos.py": BANCO | EMAIL | {"JWT_SECRET"},
    "conferir_cobranca_do_mes.py": BANCO,
    "expirar_promocoes_vagas.py": BANCO | EMAIL,  # avisa por e-mail quem saiu da lista de espera; os links dele levam o código da própria inscrição
    "avisar_prazos_de_atendimento.py": BANCO,
    "apagar_fotos_da_diretoria_vencidas.py": BANCO | ARQUIVOS,
    "expirar_intencoes_de_doacao.py": BANCO,
    "aplicar_retencao_de_dados.py": BANCO | ARQUIVOS,
    "avisar_fim_de_experiencia.py": BANCO,
    "publicar_avisos_agendados.py": BANCO,
    "tarefa_mensal_financeiro.py": BANCO,
    "fechar_eventos_encerrados.py": BANCO,
    "avisar_falha_de_rotina.py": BANCO | EMAIL,
}
QUE_ASSINAM = [
    ("tarefa-diaria-lembretes.yml", "Enviar os lembretes de mensalidade do dia", "scripts/enviar_lembretes_de_mensalidade.py"),
    ("tarefa-eventos-vagas.yml", "Enviar por e-mail os avisos do mural", "scripts/enviar_emails_de_avisos.py"),
]


def _passos(arquivo: str) -> list[str]:
    return re.split(r"(?m)^      - name: ", (FLUXOS / arquivo).read_text(encoding="utf-8"))[1:]


def test_cada_roteiro_agendado_recebe_o_que_o_codigo_exige():
    vistos = set()
    for fluxo in sorted(FLUXOS.glob("tarefa-*.yml")):
        do_ambiente: set[str] = set()
        for passo in _passos(fluxo.name):
            do_passo = set(re.findall(r"(?m)^          (\w+): ", passo)) | set(re.findall(r"(?m)^ *export (\w+)$", passo))
            for roteiro in re.findall(r"python scripts/(\w+\.py)", passo):
                vistos.add(roteiro)
                assert roteiro in EXIGE, f"{roteiro} ({fluxo.name}): diga em EXIGE as variáveis de que ele precisa"
                assert not EXIGE[roteiro] - do_ambiente - do_passo, f"{fluxo.name} não fornece a {roteiro}: {EXIGE[roteiro] - do_ambiente - do_passo}"
            do_ambiente |= set(re.findall(r'echo "(\w+)=[^\n]*" >> "\$GITHUB_ENV"', passo))
    assert vistos == set(EXIGE)


def test_quem_assina_o_link_de_descadastro_e_conhecido():
    """Outro serviço que passe a pôr o rodapé assinado num e-mail de rotina precisa do JWT_SECRET no pipeline dele: confira EXIGE."""
    quem = {p.name for p in (RAIZ / "app").rglob("*.py") if "preferencias_de_comunicacao.rodape(" in p.read_text(encoding="utf-8")}
    assert quem == {"envio_de_avisos.py", "lembretes.py", "status_do_evento.py"}  # o último só roda dentro da API


def _rodar_passo(tmp_path, arquivo, passo, segredo):
    pasta_bin = tmp_path / "bin"
    pasta_bin.mkdir()
    (pasta_bin / "az").write_text(f'#!/bin/sh\necho "$@" >> az.txt\nprintf "%s" "{segredo}"\n', encoding="utf-8", newline="\n")
    (pasta_bin / "python").write_text('#!/bin/sh\necho "$@" > python.txt\necho "$JWT_SECRET" > recebido.txt\necho RODOU\n', encoding="utf-8", newline="\n")
    for s in pasta_bin.iterdir():
        s.chmod(0o755)
    for nome in ("env.txt", "saida.txt"):
        (tmp_path / nome).write_text("", encoding="utf-8")
    (tmp_path / "passo.sh").write_text("set -e\n" + _bloco_run(arquivo, passo), encoding="utf-8", newline="\n")
    caminho = subprocess.run([BASH, "-c", "pwd"], cwd=pasta_bin, capture_output=True, text=True).stdout.strip()
    env = {k: v for k, v in os.environ.items() if k != "JWT_SECRET"} | {"GITHUB_ENV": str(tmp_path / "env.txt"), "GITHUB_OUTPUT": str(tmp_path / "saida.txt"), "LC_ALL": "C.UTF-8"}
    r = subprocess.run([BASH, "-c", f'export PATH="{caminho}:$PATH"; bash passo.sh'], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    ler = lambda nome: (tmp_path / nome).read_text(encoding="utf-8").strip() if (tmp_path / nome).exists() else None  # noqa: E731
    return r, ler


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
@pytest.mark.parametrize("arquivo, passo, roteiro", QUE_ASSINAM)
def test_o_segredo_chega_so_ao_passo_que_envia_e_mascarado(tmp_path, arquivo, passo, roteiro):
    r, ler = _rodar_passo(tmp_path, arquivo, passo, SEGREDO)
    assert r.returncode == 0, r.stderr
    assert "--name JWT-SECRET" in ler("az.txt")
    assert ler("recebido.txt") == SEGREDO
    linhas = r.stdout.splitlines()
    assert linhas.index(f"::add-mask::{SEGREDO}") < linhas.index("RODOU")
    assert [linha for linha in linhas if SEGREDO in linha] == [f"::add-mask::{SEGREDO}"]  # só a linha da máscara
    assert ler("python.txt") == roteiro  # nunca como argumento
    assert ler("env.txt") == "" and ler("saida.txt") == ""  # nem para os outros passos
    texto = (FLUXOS / arquivo).read_text(encoding="utf-8")
    assert texto.count("--name JWT-SECRET") == 1


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
@pytest.mark.parametrize("arquivo, passo, roteiro", QUE_ASSINAM)
def test_sem_o_segredo_no_cofre_o_passo_falha_sem_enviar(tmp_path, arquivo, passo, roteiro):
    r, ler = _rodar_passo(tmp_path, arquivo, passo, "")
    assert r.returncode == 1
    assert "::error::" in r.stdout and "JWT-SECRET" in r.stdout
    assert ler("python.txt") is None


@pytest.mark.parametrize("arquivo", sorted(p.name for p in FLUXOS.glob("tarefa-*.yml")))
def test_24_a_rotina_que_falha_avisa_antes_de_fechar_o_banco(arquivo):
    """Decisão do Presidente (30/12/2026): toda rotina agendada, inclusive uma nova."""
    passos = _passos(arquivo)
    [aviso] = [i for i, p in enumerate(passos) if "scripts/avisar_falha_de_rotina.py" in p]
    [fechar] = [i for i, p in enumerate(passos) if p.startswith("Fechar o banco")]
    ultimo_roteiro = max(i for i, p in enumerate(passos) if "python scripts/" in p and i != aviso)
    assert ultimo_roteiro < aviso < fechar
    assert "if: ${{ failure() && env.DATABASE_URL != '' }}" in passos[aviso]
    assert re.search(r"avisar_falha_de_rotina\.py (\w+)", passos[aviso]).group(1) in falha_de_rotina.ROTINAS


@pytest.mark.parametrize("arquivo", sorted(p.name for p in FLUXOS.glob("tarefa-*.yml")))
def test_o_trabalho_que_le_o_segredo_so_roda_na_main(arquivo):
    texto = (FLUXOS / arquivo).read_text(encoding="utf-8")
    assert re.search(r"(?m)^    if: github\.ref == 'refs/heads/main'$", texto)


@pytest.mark.parametrize("nome, modulo, funcao", [
    ("enviar_lembretes_de_mensalidade", lembretes, "rodada_de_lembretes"),
    ("enviar_emails_de_avisos", envio_de_avisos, "enviar_pendentes"),
])
def test_sem_o_segredo_o_roteiro_falha_antes_de_comecar_a_enviar(monkeypatch, capsys, nome, modulo, funcao):
    roteiro = importlib.import_module(f"scripts.{nome}")

    def nao_era_para_enviar(*_a, **_k):
        raise AssertionError("começou o envio sem o segredo")

    monkeypatch.setattr(modulo, funcao, nao_era_para_enviar)
    monkeypatch.setattr(security, "JWT_SECRET", None)
    assert roteiro.main() == 1
    assert "JWT_SECRET" in capsys.readouterr().out


# ---- a chave da rotina tem de ser a mesma da API: conferido antes do primeiro e-mail ----
ROTEIROS = [("enviar_lembretes_de_mensalidade", lembretes, "rodada_de_lembretes"), ("enviar_emails_de_avisos", envio_de_avisos, "enviar_pendentes")]


@pytest.fixture
def api_no_ar(client, monkeypatch):
    """A conferência fala com a API de verdade dos testes, e a chave que a ROTINA usa para assinar pode ser outra."""
    pedidos = []

    def get(url, params, timeout):
        assinado_por = security.JWT_SECRET
        monkeypatch.setattr(security, "JWT_SECRET", api_no_ar_chave)
        try:
            pedidos.append(url)
            return client.get(url.removeprefix(conferir_link_de_descadastro.API), params=params)
        finally:
            monkeypatch.setattr(security, "JWT_SECRET", assinado_por)

    api_no_ar_chave = security.JWT_SECRET
    monkeypatch.setattr(conferir_link_de_descadastro.httpx2, "get", get)
    monkeypatch.setattr(conferir_link_de_descadastro, "ESPERA_SEGUNDOS", 0)
    return pedidos


def test_com_a_mesma_chave_a_rotina_pode_enviar(api_no_ar):
    assert conferir_link_de_descadastro.motivo_para_nao_enviar() is None
    assert api_no_ar == ["https://api.asaf.org.br/api/publico/descadastro"]


@pytest.mark.parametrize("nome, modulo, funcao", ROTEIROS)
def test_com_outra_chave_nada_e_enviado_e_o_registro_nao_mostra_a_chave(api_no_ar, monkeypatch, capsys, nome, modulo, funcao):
    outra = "outra-chave-de-mentira-com-tamanho-suficiente"
    monkeypatch.setattr(security, "JWT_SECRET", outra)
    comecou = []
    monkeypatch.setattr(modulo, funcao, lambda *_a, **_k: comecou.append(1))
    assert importlib.import_module(f"scripts.{nome}").main() == 1
    saida = capsys.readouterr().out
    assert comecou == [] and "::error::" in saida and "nenhum e-mail foi enviado" in saida
    assert outra not in saida and "token" not in saida


@pytest.mark.parametrize("respostas, pode", [([503, 200], True), ([503, 503, 503], False), (["queda", 200], True), (["queda"] * 3, False), ([404, 200], False)])
def test_api_que_demora_a_responder_ganha_nova_tentativa_e_sem_resposta_nada_sai(monkeypatch, respostas, pode):
    fila = list(respostas)

    def get(*_a, **_k):
        r = fila.pop(0)
        if r == "queda":
            raise conferir_link_de_descadastro.httpx2.ConnectError("mensagem que não pode aparecer")
        return SimpleNamespace(status_code=r)

    monkeypatch.setattr(conferir_link_de_descadastro.httpx2, "get", get)
    monkeypatch.setattr(conferir_link_de_descadastro, "ESPERA_SEGUNDOS", 0)
    motivo = conferir_link_de_descadastro.motivo_para_nao_enviar()
    assert (motivo is None) is pode
    assert "não pode aparecer" not in (motivo or "")


def test_o_registro_publico_nao_traz_o_endereco_dos_pedidos():
    """O roteiro inteiro, com o registro seguro ligado como no pipeline, contra um servidor local que não reconhece a chave."""
    pedidos = []

    class Servidor(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - nome do http.server
            pedidos.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *_a):
            pass

    servidor = HTTPServer(("127.0.0.1", 0), Servidor)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    env = {**os.environ, "DATABASE_URL": "sqlite://", "PYTHONPATH": str(RAIZ), "PYTHONIOENCODING": "utf-8", "ASAF_REGISTRO_SEGURO": "1", "JWT_SECRET": SEGREDO * 2,
           "API_PUBLICA_URL": f"http://127.0.0.1:{servidor.server_port}"}
    try:
        r = subprocess.run([sys.executable, "scripts/enviar_lembretes_de_mensalidade.py"], cwd=RAIZ, env=env, capture_output=True, text=True, encoding="utf-8",
                           timeout=120)
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert r.returncode == 1 and "::error::" in r.stdout
    assert len(pedidos) == 1 and "token=" in pedidos[0]
    saida = r.stdout + r.stderr
    assert pedidos[0].split("token=")[1] not in saida and "token=" not in saida and "127.0.0.1" not in saida
