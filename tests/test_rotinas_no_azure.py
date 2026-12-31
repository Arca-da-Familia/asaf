"""As rotinas que usam o banco rodam no Azure (tarefas do Container Apps) com a imagem da API: o que cada uma roda, o que recebe, a que horas e quem publica a imagem."""
import importlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import uma_rodada_por_vez as trava
from app.services import comunicacao
from scripts import rodar_rotina, tarefa_mensal_financeiro
from tests.test_registro_seguro import _bloco_run
from tests.test_tarefas_segredos_dos_pipelines import BANCO, EXIGE

RAIZ = Path(__file__).resolve().parent.parent
FLUXOS = RAIZ / ".github" / "workflows"
INFRA = RAIZ / "infra"
BASH = shutil.which("bash")
BICEP = shutil.which("bicep") or next((str(p) for p in (Path.home() / ".azure" / "bin").glob("bicep*")), None)
FLUXO_DE = {
    "avisos": "tarefa-eventos-vagas.yml", "lembretes": "tarefa-diaria-lembretes.yml", "eventos": "tarefa-fechamento-eventos.yml", "mensal": "tarefa-mensal-financeiro.yml",
}
SO_LEEM = {"conferir_cobranca_do_mes"}
CONFIG = json.loads((INFRA / "rotinas.json").read_text(encoding="utf-8"))


# ---- o que cada rotina roda ----
@pytest.mark.parametrize("rotina, fluxo", FLUXO_DE.items())
def test_a_rotina_do_azure_roda_os_mesmos_roteiros_na_mesma_ordem_do_fluxo_a_mao(rotina, fluxo):
    do_fluxo = re.findall(r"python scripts/(\w+)\.py", (FLUXOS / fluxo).read_text(encoding="utf-8"))
    assert list(rodar_rotina.ROTINAS[rotina]) == [r for r in do_fluxo if r != "avisar_falha_de_rotina"]


def test_nenhuma_rotina_fica_de_fora():
    assert set(rodar_rotina.ROTINAS) == set(FLUXO_DE) == set(CONFIG)


@pytest.fixture
def passos(monkeypatch):
    """Roteiros de mentira: nome -> código de saída, ou o erro que ele levanta. Devolve a ordem em que rodaram."""
    rodaram, resultados = [], {}

    def importar(nome):
        nome = nome.removeprefix("scripts.")

        def main(*argumentos):
            rodaram.append((nome, *argumentos))
            resultado = resultados.get(nome, 0)
            if isinstance(resultado, BaseException):
                raise resultado
            return resultado

        return SimpleNamespace(main=main)

    monkeypatch.setattr(rodar_rotina, "importar", importar)
    monkeypatch.setattr(rodar_rotina, "tem_aviso_de_falha", lambda: True)
    return SimpleNamespace(rodaram=rodaram, resultados=resultados)


def test_tudo_certo_termina_com_a_linha_que_o_alerta_procura(passos, capsys):
    assert rodar_rotina.main("lembretes") == 0
    assert passos.rodaram == [("enviar_lembretes_de_mensalidade",), ("conferir_cobranca_do_mes",)]
    assert capsys.readouterr().out.splitlines()[-1] == "[rotina] terminou: lembretes, certo"


@pytest.mark.parametrize("problema", [1, RuntimeError("cpf 000.000.000-00"), SystemExit(1)])
def test_um_passo_que_falha_nao_impede_os_outros_e_a_falha_aparece_e_avisa(passos, capsys, caplog, problema):
    passos.resultados["avisar_prazos_de_atendimento"] = problema
    assert rodar_rotina.main("avisos") == 1
    assert [p[0] for p in passos.rodaram] == [*rodar_rotina.ROTINAS["avisos"], "avisar_falha_de_rotina"]
    assert passos.rodaram[-1] == ("avisar_falha_de_rotina", "avisos")
    ultima = capsys.readouterr().out.splitlines()[-1]
    assert ultima == "[rotina] terminou: avisos, com falha em avisar_prazos_de_atendimento"


def test_o_aviso_que_nao_sai_nao_esconde_a_falha(passos, capsys):
    passos.resultados.update(fechar_eventos_encerrados=1, avisar_falha_de_rotina=RuntimeError("sem banco"))
    assert rodar_rotina.main("eventos") == 1
    assert "com falha em fechar_eventos_encerrados" in capsys.readouterr().out


def test_sem_o_roteiro_do_aviso_nesta_versao_a_rotina_so_acusa(passos, monkeypatch):
    monkeypatch.setattr(rodar_rotina, "tem_aviso_de_falha", lambda: False)
    passos.resultados["fechar_eventos_encerrados"] = 1
    assert rodar_rotina.main("eventos") == 1
    assert len(passos.rodaram) == 1


@pytest.mark.skipif(not rodar_rotina.tem_aviso_de_falha(), reason="o aviso de falha (sino e e-mail) ainda não está nesta versão")
def test_o_aviso_de_falha_conhece_as_quatro_rotinas():
    from app.services import falha_de_rotina

    assert set(falha_de_rotina.ROTINAS) == set(rodar_rotina.ROTINAS)


def test_rotina_desconhecida_nao_roda_nada(passos):
    assert rodar_rotina.main("outra") == 1 and passos.rodaram == []


# ---- repetir ou rodar junto não faz em dobro (a prova no banco está em test_uma_rodada_por_vez_postgres.py) ----
def test_todo_roteiro_que_grava_ou_envia_tem_a_trava():
    for passo in {p for passos in rodar_rotina.ROTINAS.values() for p in passos}:
        assert hasattr(importlib.import_module(f"scripts.{passo}").main, "__wrapped__") is (passo not in SO_LEEM), passo


def test_a_trava_usa_o_nome_do_arquivo_tambem_quando_ele_e_rodado_direto():
    """Rodado pelo GitHub o módulo se chama `__main__`; a trava tem de ser a mesma da rodada do Azure."""
    from scripts import expirar_promocoes_vagas

    assert trava.nome_de(expirar_promocoes_vagas.main.__wrapped__) == "expirar_promocoes_vagas"


@pytest.mark.parametrize("utc, competencia", [
    (datetime(2087, 1, 31, 23, 59), "2087-01"), (datetime(2087, 2, 1, 2, 59), "2087-01"), (datetime(2087, 2, 1, 3, 0), "2087-02"), (datetime(2087, 2, 1, 9, 5), "2087-02"),
])
def test_o_mes_cobrado_e_o_de_belem(monkeypatch, utc, competencia):
    """Rodada à mão na noite do último dia, em Belém ainda é o mês que termina: a cobrança do mês seguinte não pode sair antes da hora."""
    class Relogio(datetime):
        @classmethod
        def utcnow(cls):
            return utc

    cobradas = []
    monkeypatch.setattr(comunicacao, "datetime", Relogio)
    for parte in ("_cobrancas_do_mes", "_contas_a_pagar_do_mes"):
        monkeypatch.setattr(tarefa_mensal_financeiro, parte, lambda _db, mes: cobradas.append(mes) or True)
    assert tarefa_mensal_financeiro.main() == 0
    assert cobradas == [competencia, competencia]


# ---- horários, limites e o que cada tarefa recebe ----
def test_os_horarios_em_belem():
    assert {rotina: c["cron"] for rotina, c in CONFIG.items()} == {
        "avisos": "*/15 * * * *",
        "eventos": "5 6 * * *",  # 03:05 em Belém (UTC-3, sem horário de verão)
        "mensal": "5 9 1 * *",  # 06:05 do dia 1
        "lembretes": "5 12 * * *",  # 09:05, depois da cobrança do mês
    }


@pytest.mark.parametrize("fluxo", FLUXO_DE.values())
def test_no_github_a_rotina_so_roda_a_mao(fluxo):
    """Um agendador só. O fluxo continua lá para o dia em que o Azure não puder rodar."""
    gatilho = re.sub(r"(?m)^\s*#.*$", "", (FLUXOS / fluxo).read_text(encoding="utf-8").split("\non:\n")[1].split("permissions:")[0])
    assert gatilho.split() == ["workflow_dispatch:", "{}"]


def test_a_rodada_acaba_antes_da_seguinte_e_quem_envia_nao_repete():
    assert CONFIG["avisos"]["limiteSegundos"] < 15 * 60
    assert all(c["limiteSegundos"] < 24 * 3600 for c in CONFIG.values())
    assert {r for r, c in CONFIG.items() if c["novasTentativas"]} == {"mensal"}  # tudo ou nada no banco: tentar de novo é seguro


def test_so_recebe_a_chave_que_assina_e_o_armazenamento_quem_precisa():
    for rotina, passos in rodar_rotina.ROTINAS.items():
        exige = set().union(*(EXIGE[f"{p}.py"] for p in passos))
        assert CONFIG[rotina]["assinaLinks"] is ("JWT_SECRET" in exige), rotina
        assert CONFIG[rotina]["mexeEmArquivos"] is ("ARMAZENAMENTO_BLOB_URL" in exige), rotina


@pytest.fixture(scope="module")
def compilar(tmp_path_factory):
    if not BICEP:
        if os.environ.get("CI"):
            pytest.fail("a máquina do GitHub deveria ter o bicep")
        pytest.skip("precisa do bicep")

    def _compilar(arquivo):
        saida = tmp_path_factory.mktemp("bicep") / "modelo.json"
        r = subprocess.run([BICEP, "build", str(INFRA / arquivo), "--outfile", str(saida)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert r.returncode == 0 and "Warning" not in r.stderr, r.stderr
        return json.loads(saida.read_text(encoding="utf-8"))

    return _compilar


def test_os_modelos_do_azure_compilam_sem_aviso(compilar):
    assert compilar("rotinas.bicep")["resources"] and compilar("rotinas-acessos.bicep")["resources"]


def test_o_modelo_das_tarefas(compilar):
    modelo = compilar("rotinas.bicep")
    recursos = modelo["resources"]
    recursos = list(recursos.values()) if isinstance(recursos, dict) else recursos
    tipos = {r["type"] for r in recursos if not r.get("existing")}
    assert tipos == {"Microsoft.App/jobs"}  # a publicação só mexe nas tarefas: nem papel, nem cofre, nem identidade
    configuracao = json.dumps(next(r for r in recursos if r["type"] == "Microsoft.App/jobs"))
    assert "keyVaultUrl" in configuracao and "identitySettings" in configuracao and "'None'" in configuracao.replace('"None"', "'None'")


TEXTO = (INFRA / "rotinas.bicep").read_text(encoding="utf-8")


def test_nenhum_segredo_por_valor_e_a_homologacao_so_le_os_segredos_dela():
    assert "@secure" not in TEXTO and not re.search(r"\bvalue: *'[^']*(://[^']*@|postgres)", TEXTO)
    segredos = TEXTO.split("var segredosDoAmbiente")[1].split("\nvar ")[0]
    producao, homologacao = segredos.split("homologacao:")
    assert set(re.findall(r"noCofre: '([^']+)'", homologacao)) == {"HML-DATABASE-URL", "HML-JWT-SECRET"}
    assert set(re.findall(r"noCofre: '([^']+)'", producao)) == {
        "DATABASE-URL", "JWT-SECRET", "SMTP-HOST", "SMTP-PORTA", "SMTP-USUARIO", "SMTP-SENHA", "SMTP-REMETENTE",
    }
    variaveis = set(re.findall(r"variavel: '([^']+)'", producao)) | set(re.findall(r"name: '([A-Z_]+)'", TEXTO))
    assert set().union(*EXIGE.values()) <= variaveis
    assert BANCO <= variaveis


def test_a_homologacao_so_dispara_a_mao():
    assert re.search(r"triggerType: ambiente == 'producao' \? 'Schedule' : 'Manual'", TEXTO)


def test_o_alerta_procura_a_linha_que_a_rotina_escreve_e_ignora_a_homologacao(passos, capsys):
    """A consulta foi provada no Log Analytics com registros inventados (31/12/2026); aqui, que ela e o programa continuam falando a mesma língua."""
    consulta = (INFRA / "rotina-parada.kql").read_text(encoding="utf-8")
    comeco, fim = re.search(r'Log_s startswith "([^"]+)" and Log_s endswith "([^"]+)"', consulta).groups()
    for rotina in rodar_rotina.ROTINAS:
        assert f'"{rotina}", ' in consulta.split("datatable")[1].split("]")[0]
        rodar_rotina.main(rotina)
        linha = capsys.readouterr().out.splitlines()[-1]
        assert linha.startswith(comeco) and linha.endswith(fim) and re.search(r"terminou: (\w+),", linha)[1] == rotina
    passos.resultados["tarefa_mensal_financeiro"] = 1
    rodar_rotina.main("mensal")
    assert not capsys.readouterr().out.splitlines()[-1].endswith(fim)
    assert '!contains "-hml"' in consulta and "-hml" in TEXTO.split("var sufixo")[1].splitlines()[0]


# ---- a imagem é a da API, na publicação e na volta de versão ----
def test_a_imagem_da_api_leva_os_roteiros_e_mudar_um_deles_publica():
    assert re.search(r"(?m)^COPY scripts/ scripts/$", (RAIZ / "Dockerfile").read_text(encoding="utf-8"))
    gatilho = (FLUXOS / "deploy-api.yml").read_text(encoding="utf-8").split("workflow_dispatch")[0]
    for caminho in ("scripts/**", "infra/rotinas.bicep", "infra/rotinas.json"):
        assert f'"{caminho}"' in gatilho


PASSO = "Leva a imagem às rotinas do Azure"
AMBIENTES = {"deploy-api.yml": "producao", "deploy-homologacao.yml": "homologacao", "reverter-api.yml": "producao"}


def _rodar_passo(tmp_path, fluxo, *, tarefas="1", tem_roteiro=True, raiz=RAIZ):
    pasta_bin = tmp_path / "bin"
    pasta_bin.mkdir()
    (pasta_bin / "az").write_text(
        f'#!/bin/sh\necho "$@" >> az.txt\ncase "$*" in *"job list"*) [ "{tarefas}" = erro ] && exit 1; echo "{tarefas}";; esac\n', encoding="utf-8", newline="\n")
    (pasta_bin / "git").write_text(f"#!/bin/sh\nexit {0 if tem_roteiro else 1}\n", encoding="utf-8", newline="\n")
    for s in pasta_bin.iterdir():
        s.chmod(0o755)
    script = re.sub(r"\$\{\{ env\.(\w+) \}\}", r"${\1}", _bloco_run(fluxo, PASSO)).replace("${{ github.sha }}", "abc123")
    assert "${{" not in script
    (tmp_path / "passo.sh").write_text("set -e\n" + script, encoding="utf-8", newline="\n")
    aqui = subprocess.run([BASH, "-c", "pwd"], cwd=pasta_bin, capture_output=True, text=True).stdout.strip()
    env = {**os.environ, "RESOURCE_GROUP": "rg", "REGISTRY": "reg", "IMAGE_NAME": "img", "CODIGO_SHA": "abc123", "MARCA": "abc123", "PREFIXO": "", "AMBIENTE": "producao"}
    for pasta in ("infra",):
        if raiz:
            shutil.copytree(raiz / pasta, tmp_path / pasta)
    r = subprocess.run([BASH, "-c", f'export PATH="{aqui}:$PATH"; bash passo.sh'], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    az = (tmp_path / "az.txt").read_text(encoding="utf-8") if (tmp_path / "az.txt").exists() else ""
    return r, az


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
@pytest.mark.parametrize("fluxo, ambiente", AMBIENTES.items())
def test_com_as_tarefas_criadas_a_publicacao_e_a_volta_levam_a_mesma_imagem(tmp_path, fluxo, ambiente):
    r, az = _rodar_passo(tmp_path, fluxo)
    assert r.returncode == 0, r.stdout + r.stderr
    marca = "hml-abc123" if ambiente == "homologacao" else "abc123"
    assert f"deployment group create --resource-group rg --name rotinas-{ambiente} --template-file infra/rotinas.bicep" in az
    assert f"ambiente={ambiente} imagem=reg.azurecr.io/img:{marca}" in az


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
@pytest.mark.parametrize("fluxo", AMBIENTES)
def test_enquanto_as_tarefas_nao_existem_nada_e_criado(tmp_path, fluxo):
    r, az = _rodar_passo(tmp_path, fluxo, tarefas="0")
    assert r.returncode == 0 and "deployment" not in az and "::notice::" in r.stdout


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
@pytest.mark.parametrize("fluxo", AMBIENTES)
def test_sem_saber_se_as_tarefas_existem_o_passo_falha(tmp_path, fluxo):
    r, az = _rodar_passo(tmp_path, fluxo, tarefas="erro")
    assert r.returncode != 0 and "deployment" not in az


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
def test_voltar_a_uma_versao_sem_as_rotinas_nao_as_quebra(tmp_path):
    """A imagem antiga não tem os roteiros: as rotinas ficam na imagem em que estão, com aviso."""
    r, az = _rodar_passo(tmp_path, "reverter-api.yml", tem_roteiro=False)
    assert r.returncode == 0 and "deployment" not in az and "::warning::" in r.stdout


@pytest.mark.skipif(BASH is None, reason="precisa do bash")
def test_publicar_na_homologacao_um_ramo_antigo_nao_falha(tmp_path):
    r, az = _rodar_passo(tmp_path, "deploy-homologacao.yml", raiz=None)
    assert r.returncode == 0 and "deployment" not in az
