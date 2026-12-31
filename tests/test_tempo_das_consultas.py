"""v9.6w - a Visão geral do Financeiro (`GET /api/financeiro/pendencias`) e as Contas financeiras (`GET /api/contas-financeiras/`) faziam uma ou mais
consultas ao banco POR pedido de compra e POR conta: com o volume da homologação passavam da meta de 500 ms (robô v9.2b-01).

As promessas que estes testes travam:
  1. o número de consultas não cresce com o número de pedidos de compra, de pessoas que pediram, nem de contas;
  2. o resultado é o da regra: as funções `_antes_*` daqui são a regra (a de Compras, v9.6f) consulta por consulta, e cada pessoa é comparada em cada pedido
     (quem pediu, quem já assinou, cargo, mandato encerrado, delegação vigente, vencida e futura, conflito de interesse, faixa sobreposta, valor sem
     faixa, cotação faltando);
  3. o saldo de cada conta é o de antes: sem movimento, com débito e crédito, com estorno e com centavos.

O banco dos testes é um só para a suíte inteira: os cargos e as faixas de valor daqui são só daqui, e os pedidos, as pessoas e as faixas que o teste cria ele apaga."""
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import distinct, event, func

from app.database import engine
from app.models.associados import Associado
from app.models.compras import AlcadaAprovacao, AprovacaoCompra, CotacaoCompra, DelegacaoAprovacao, SolicitacaoCompra
from app.models.core import Usuario
from app.models.financeiro import ContaFinanceira, Exercicio, Fornecedor, LancamentoContabil, PartidaContabil, PlanoDeContas
from app.models.mandatos import DeclaracaoConflitoInteresse, Mandato
from app.services import compras, contabilidade
from app.services.mandatos import mandatos_vigentes_do_associado
from tests.apoio_mandatos import com_segundo_passo
from tests.test_documentos_institucionais import _usuario

MILHOES = Decimal("70000000")  # faixas de valor que nenhum outro teste usa


@contextmanager
def _contar_consultas():
    consultas = []

    def anotar(_conexao, _cursor, comando, *_resto):
        consultas.append(comando)

    event.listen(engine, "before_cursor_execute", anotar)
    try:
        yield consultas
    finally:
        event.remove(engine, "before_cursor_execute", anotar)


# ---------------------------------------------------------------- a regra, consulta por consulta: a faixa da v9.6v e a assinatura da v9.6f
def _antes_alcada_aplicavel(db, valor):
    alcada = (
        db.query(AlcadaAprovacao).filter(AlcadaAprovacao.ativo.is_(True), AlcadaAprovacao.valor_minimo <= valor)
        .filter((AlcadaAprovacao.valor_maximo.is_(None)) | (AlcadaAprovacao.valor_maximo >= valor))
        .order_by(AlcadaAprovacao.valor_minimo.desc()).first()
    )
    if not alcada:
        raise HTTPException(status_code=400, detail="sem faixa")
    return alcada


def _antes_cargos(db, id_associado):
    return {m.cargo_codigo for m in mandatos_vigentes_do_associado(db, id_associado)}


def _antes_associado(db, id_usuario):
    associado = db.query(Associado).filter(Associado.id_usuario == id_usuario).first() if id_usuario else None
    return associado.id_associado if associado else None


def _antes_conflito(db, id_associado, id_fornecedor):
    return any(
        d.id_fornecedor is None or d.id_fornecedor == id_fornecedor for d in db.query(DeclaracaoConflitoInteresse).filter(
            DeclaracaoConflitoInteresse.id_associado == id_associado, DeclaracaoConflitoInteresse.ativa.is_(True),
        ).all()
    )


def _antes_assinaturas(db, solicitacao):
    return (
        db.query(AprovacaoCompra).filter(AprovacaoCompra.id_solicitacao == solicitacao.id_solicitacao)
        .order_by(AprovacaoCompra.data_aprovacao, AprovacaoCompra.id_aprovacao).all()
    )


def _antes_pode_aprovar(db, id_usuario, solicitacao, alcada):
    """A regra de Compras (v9.6f): (pode, motivo, assina, delegação usada)."""
    if id_usuario == solicitacao.id_usuario_solicitante:
        return False, "Quem solicitou a compra não pode aprová-la (segregação de funções).", False, None
    eu, quem_pediu = _antes_associado(db, id_usuario), _antes_associado(db, solicitacao.id_usuario_solicitante)
    if eu is None:
        return False, "Aprovador não está vinculado a um associado com mandato.", False, None
    if _antes_conflito(db, eu, solicitacao.id_fornecedor):
        return False, "Aprovador tem declaração de conflito de interesse ativa envolvendo este fornecedor - use outro aprovador.", False, None
    autorizados = set(alcada.cargos_autorizados.split(","))
    poderes = [(eu, None)] if _antes_cargos(db, eu) & autorizados else []
    agora = datetime.utcnow()
    for delegacao in db.query(DelegacaoAprovacao).filter(
        DelegacaoAprovacao.id_associado_delegado == eu, DelegacaoAprovacao.data_inicio <= agora, DelegacaoAprovacao.data_fim >= agora,
    ).order_by(DelegacaoAprovacao.id_delegacao.desc()).all():
        if _antes_cargos(db, delegacao.id_associado_delegante) & autorizados:
            poderes.append((delegacao.id_associado_delegante, delegacao.id_delegacao))
    if not poderes:
        return False, f"Aprovador não tem o cargo exigido para esta alçada ({compras._nomes_dos_cargos(db, autorizados)}).", False, None
    poderes = [p for p in poderes if p[0] != quem_pediu]
    if not poderes:
        return False, "Quem lhe delegou a aprovação foi quem pediu esta compra, e quem pede não aprova, nem por delegação.", False, None
    poderes = [p for p in poderes if not _antes_conflito(db, p[0], solicitacao.id_fornecedor)]
    if not poderes:
        return False, (
            "Quem lhe delegou a aprovação declarou conflito de interesse com este fornecedor, e o conflito vale também para quem recebeu a delegação - "
            "use outro aprovador."
        ), False, None
    dadas = _antes_assinaturas(db, solicitacao)
    titulares = {
        db.get(DelegacaoAprovacao, a.id_delegacao_usada).id_associado_delegante if a.id_delegacao_usada else a.id_associado_creditado for a in dadas
    } - {None, quem_pediu}
    ja_assinou = any(a.id_usuario_aprovador == id_usuario for a in dadas)
    livres = [p for p in poderes if p[0] not in titulares]
    if livres and not ja_assinou:
        return True, None, True, livres[0][1]
    if len(titulares) >= (2 if alcada.exige_dupla_assinatura else 1):
        return True, None, False, None
    if ja_assinou:
        return False, "Este usuário já aprovou esta solicitação.", False, None
    return False, (
        "As duas assinaturas precisam vir de pessoas diferentes: quem delega a aprovação e quem a recebe contam como uma só, e esta compra já tem essa."
    ), False, None


def _pode_agora(db, id_usuario, solicitacao, alcada):
    d = compras._pode_aprovar(
        db, aprovador=compras.ler_aprovador(db, id_usuario), solicitacao=solicitacao, alcada=alcada,
        assinaturas=compras._ler_assinaturas(db, [solicitacao])[solicitacao.id_solicitacao],
    )
    return d.pode, d.motivo, d.assina, d.id_delegacao


def _antes_que_aguardam(db, id_usuario):
    resultado = []
    for s in (
        db.query(SolicitacaoCompra).filter(SolicitacaoCompra.status == "Aguardando Aprovação")
        .order_by(SolicitacaoCompra.data_solicitacao, SolicitacaoCompra.id_solicitacao).all()
    ):
        try:
            alcada = _antes_alcada_aplicavel(db, s.valor_estimado)
        except HTTPException:
            continue
        if not _antes_pode_aprovar(db, id_usuario, s, alcada)[0]:
            continue
        cotacoes = db.query(func.count(distinct(CotacaoCompra.id_fornecedor))).filter(CotacaoCompra.id_solicitacao == s.id_solicitacao).scalar() or 0
        resultado.append({
            "solicitacao": s, "alcada": alcada, "cargos": compras._nomes_dos_cargos(db, set(alcada.cargos_autorizados.split(","))),
            "exigidas": 2 if alcada.exige_dupla_assinatura else 1, "assinaturas": _antes_assinaturas(db, s),
            "id_associado_de_quem_pediu": _antes_associado(db, s.id_usuario_solicitante),
            "faltam_cotacoes": max(0, 2 - cotacoes) if s.valor_estimado >= compras._valor_minimo_cotacao(db) else 0,
        })
    return resultado


# ---------------------------------------------------------------- o cenário
class Cenario:
    def __init__(self, db):
        self.db, self.marca, self.criados = db, uuid.uuid4().hex[:8], []
        self.cargo_a, self.cargo_b = f"TEMPO_A_{self.marca}", f"TEMPO_B_{self.marca}"
        self.agora = datetime.utcnow()
        self.despesa = self.novo(PlanoDeContas(codigo_contabil=f"4.9.{self.marca}", descricao_conta="Despesa do tempo", tipo="Despesa"))
        self.fornecedores = [self.novo(Fornecedor(razao_social=f"Fornecedor {i} {self.marca}", cnpj=f"tempo-{i}-{self.marca}")) for i in range(2)]

    def novo(self, objeto):
        self.db.add(objeto)
        self.db.flush()
        self.criados.append(objeto)
        return objeto

    def pessoa(self, nome, *cargos, com_associado=True, inicio=-30, fim=30, encerrado=None):
        usuario = self.novo(Usuario(email=f"{nome}-{self.marca}@example.org", senha_hash="x", ativo=True))
        if not com_associado:
            return usuario.id_usuario, None
        associado = self.novo(Associado(nome_completo=f"{nome} de Teste {self.marca}", id_usuario=usuario.id_usuario))
        self.criados.insert(self.criados.index(associado), associado.pessoa)  # apagada depois do associado
        for cargo in cargos:
            self.novo(Mandato(
                id_associado=associado.id_associado, orgao_codigo="TEMPO", cargo_codigo=cargo, data_inicio=self.agora + timedelta(days=inicio),
                data_fim_previsto=self.agora + timedelta(days=fim), data_fim_efetivo=self.agora + timedelta(days=encerrado) if encerrado else None,
            ))
        return usuario.id_usuario, associado.id_associado

    def delega(self, de, para, inicio, fim):
        return self.novo(DelegacaoAprovacao(
            id_associado_delegante=de, id_associado_delegado=para, data_inicio=self.agora + timedelta(days=inicio),
            data_fim=self.agora + timedelta(days=fim), motivo="Férias",
        ))

    def faixa(self, minimo, maximo, *cargos, dupla=False, ativo=True):
        return self.novo(AlcadaAprovacao(
            valor_minimo=MILHOES + minimo, valor_maximo=None if maximo is None else MILHOES + maximo, cargos_autorizados=",".join(cargos),
            exige_dupla_assinatura=dupla, ativo=ativo,
        ))

    def pedido(self, valor, quem=None, fornecedor=None, status="Aguardando Aprovação", assinaram=(), cotaram=()):
        s = self.novo(SolicitacaoCompra(
            descricao=f"Pedido {valor}", valor_estimado=MILHOES + Decimal(str(valor)), id_conta_contabil=self.despesa.id_conta, id_usuario_solicitante=quem,
            id_fornecedor=fornecedor, status=status,
        ))
        for id_usuario in assinaram:
            delegacao = compras.ler_aprovador(self.db, id_usuario).delegacoes[:1]
            self.novo(AprovacaoCompra(
                id_solicitacao=s.id_solicitacao, id_usuario_aprovador=id_usuario, id_associado_creditado=_antes_associado(self.db, id_usuario),
                id_delegacao_usada=delegacao[0][0] if delegacao else None,
            ))
        for id_fornecedor in cotaram:
            self.novo(CotacaoCompra(id_solicitacao=s.id_solicitacao, id_fornecedor=id_fornecedor, valor=Decimal("1")))
        return s

    def apagar(self):
        self.db.rollback()
        for objeto in reversed(self.criados):
            self.db.delete(objeto)
            self.db.flush()
        self.db.commit()


@pytest.fixture()
def cenario(db):
    c = Cenario(db)
    yield c
    c.apagar()


def test_as_compras_que_esperam_a_assinatura_sao_as_mesmas_de_antes(cenario, db):
    c = cenario
    f1, f2 = (f.id_fornecedor for f in c.fornecedores)
    titular_u, titular = c.pessoa("Titular", c.cargo_a)
    outro_u, outro = c.pessoa("Outro", c.cargo_b)
    _, saiu = c.pessoa("Saiu", c.cargo_a, encerrado=-1)
    _, venceu = c.pessoa("Venceu", c.cargo_a, inicio=-60, fim=-1)
    futuro_u, _ = c.pessoa("Futuro", c.cargo_a, inicio=5)
    pessoas = {"titular": titular_u, "outro": outro_u, "futuro": futuro_u, "sem associado": c.pessoa("Visita", com_associado=False)[0]}
    for nome, (de, inicio, fim) in {
        "delegação vigente": (titular, -1, 1), "delegação vencida": (titular, -9, -1), "delegação futura": (titular, 1, 9),
        "delegação de quem saiu": (saiu, -1, 1), "delegação de mandato vencido": (venceu, -1, 1), "delegação de outro cargo": (outro, -1, 1),
    }.items():
        pessoas[nome], associado = c.pessoa(nome.replace(" ", "-"))
        c.delega(de, associado, inicio, fim)
    # duas delegações: vale a que tem o cargo da faixa
    pessoas["duas delegações"], associado = c.pessoa("Duas")
    c.delega(outro, associado, -1, 1)
    c.delega(titular, associado, -1, 1)
    # conflito de interesse: com um fornecedor, com qualquer um, já desfeito, e o de quem recebeu a delegação
    for nome, fornecedor, ativa, delegado in (("conflito com um", f1, True, False), ("conflito geral", None, True, False),
                                               ("conflito desfeito", None, False, False), ("delegado com conflito", f1, True, True)):
        pessoas[nome], associado = c.pessoa(nome.replace(" ", "-"), *(() if delegado else (c.cargo_a,)))
        if delegado:
            c.delega(titular, associado, -1, 1)
        c.novo(DeclaracaoConflitoInteresse(id_associado=associado, descricao="Parente", id_fornecedor=fornecedor, ativa=ativa))

    c.faixa(0, 1000, c.cargo_a)
    c.faixa(500, 600, c.cargo_a, c.cargo_b, dupla=True)  # sobreposta: vale a que começa mais alto
    c.faixa(550, 560, c.cargo_b, ativo=False)
    c.faixa(2000, 3000, c.cargo_b, dupla=True)
    valores = ("0", "499.99", "500", "555", "600", "600.01", "1000", "1000.01", "2000", "3000.01")
    for valor, fornecedor in [*((v, f1) for v in valores), ("0", None), ("0", f2), ("555", None), ("555", f2)]:
        c.pedido(valor, fornecedor=fornecedor, cotaram={None: (), f1: (f1, f1), f2: (f1, f2)}[fornecedor])
    for nome in ("titular", "outro", "delegação vigente", "duas delegações"):
        c.pedido("555", quem=pessoas[nome])
        c.pedido("555", quem=futuro_u, assinaram=(pessoas[nome],))
    for status in ("Aprovada", "Reprovada", "Paga", "Aguardando Cotação"):
        c.pedido("10", status=status)
    db.commit()

    meus = [o for o in c.criados if isinstance(o, SolicitacaoCompra)]
    vistos = {}
    for nome, id_usuario in pessoas.items():
        antes = _antes_que_aguardam(db, id_usuario)
        assert compras.solicitacoes_que_aguardam_a_assinatura(db, id_usuario) == antes, nome
        vistos[nome] = len(antes)
        # a regra de quem pode assinar (a mesma de `aprovar_solicitacao`), com o motivo da recusa e a delegação usada
        for s in (x for x in meus if x.id_usuario_solicitante in (None, id_usuario)):
            try:
                alcada = _antes_alcada_aplicavel(db, s.valor_estimado)
            except HTTPException:
                with pytest.raises(HTTPException) as recusa:
                    compras.alcada_aplicavel(db, s.valor_estimado)
                assert recusa.value.status_code == 400 and "Nenhuma alçada de aprovação configurada para o valor R$" in recusa.value.detail
                continue
            assert compras.alcada_aplicavel(db, s.valor_estimado) is alcada
            esperado = _antes_pode_aprovar(db, id_usuario, s, alcada)
            assert _pode_agora(db, id_usuario, s, alcada) == esperado, (nome, s.descricao)
    # o cenário exercita os dois lados: quem pode vê pedidos, quem não pode não vê nenhum
    for nome in ("titular", "outro", "delegação vigente", "duas delegações", "conflito com um", "conflito desfeito", "delegado com conflito", "delegação de outro cargo"):
        assert vistos[nome] > 0, nome
    for nome in ("futuro", "sem associado", "delegação vencida", "delegação futura", "delegação de quem saiu", "delegação de mandato vencido", "conflito geral"):
        assert vistos[nome] == 0, nome


def test_faixas_empatadas_vale_a_cadastrada_primeiro_e_das_delegacoes_a_mais_recente(cenario, db):
    """Duas faixas ativas que começam no mesmo valor (o cadastro aceita): a consulta de antes não dizia qual vinha primeiro, e o banco podia trocar depois de uma
    alteração. Agora vale a cadastrada primeiro, na lista e na hora de assinar; e ela é sempre uma das que a regra de antes aceitava."""
    c = cenario
    a_u, a = c.pessoa("Cargo-a", c.cargo_a)
    b_u, b = c.pessoa("Cargo-b", c.cargo_b)
    delegado_u, delegado = c.pessoa("Delegado")
    primeira = c.faixa(100, 900, c.cargo_a, c.cargo_b)
    segunda = c.faixa(100, 900, c.cargo_a, dupla=True)
    terceira = c.faixa(100, 200, c.cargo_b)
    pedido = c.pedido("150")
    primeira_delegacao = c.delega(b, delegado, -1, 1)
    segunda_delegacao = c.delega(a, delegado, -1, 1)
    db.commit()

    def confere(faixa, quem_assina):
        assert compras.alcada_aplicavel(db, pedido.valor_estimado) is faixa
        assert faixa.ativo and faixa.valor_minimo == _antes_alcada_aplicavel(db, pedido.valor_estimado).valor_minimo
        for id_usuario in (a_u, b_u, delegado_u):
            vistas = [x["alcada"] for x in compras.solicitacoes_que_aguardam_a_assinatura(db, id_usuario) if x["solicitacao"] is pedido]
            assert vistas == ([faixa] if id_usuario in quem_assina else [])
            assert _pode_agora(db, id_usuario, pedido, faixa) == _antes_pode_aprovar(db, id_usuario, pedido, faixa)

    def delegacao_usada(faixa):
        return _pode_agora(db, delegado_u, pedido, faixa)[3]

    confere(primeira, (a_u, b_u, delegado_u))
    assert delegacao_usada(primeira) == segunda_delegacao.id_delegacao
    # desativar e reativar (ou mexer numa delegação) muda a ordem em que o banco guarda as linhas, não a escolha
    primeira.ativo = False
    db.commit()
    confere(segunda, (a_u, delegado_u))
    assert delegacao_usada(segunda) == segunda_delegacao.id_delegacao
    primeira.ativo = True
    primeira_delegacao.motivo = "Viagem"
    db.commit()
    confere(primeira, (a_u, b_u, delegado_u))
    assert delegacao_usada(primeira) == segunda_delegacao.id_delegacao
    segunda.ativo = primeira.ativo = False
    db.commit()
    confere(terceira, (b_u, delegado_u))
    assert delegacao_usada(terceira) == primeira_delegacao.id_delegacao


def test_as_consultas_das_pendencias_nao_crescem_com_os_pedidos(client, cenario, db):
    c = cenario
    headers = _usuario(db, "financeiro")
    id_usuario = db.query(func.max(Usuario.id_usuario)).scalar()
    associado = c.novo(Associado(nome_completo=f"Quem assina {c.marca}", id_usuario=id_usuario))
    c.criados.insert(c.criados.index(associado), associado.pessoa)
    c.novo(Mandato(id_associado=associado.id_associado, orgao_codigo="TEMPO", cargo_codigo=c.cargo_a, data_inicio=c.agora - timedelta(days=1),
                   data_fim_previsto=c.agora + timedelta(days=1)))
    com_segundo_passo(db, associado.id_associado)  # v9.6t: quem tem cargo em vigor só entra com a verificação em duas etapas
    c.faixa(0, 1000, c.cargo_a)
    c.faixa(2000, 3000, c.cargo_b)

    def pedidos(quantos):
        # metade espera a assinatura desta pessoa, metade é recusada pelo cargo; cada um pedido por uma pessoa diferente. Datas antigas: são os primeiros
        for i in range(quantos):
            s = c.pedido("10" if i % 2 else "2500", quem=c.pessoa(f"Pediu-{i}-{uuid.uuid4().hex[:6]}")[0], fornecedor=c.fornecedores[0].id_fornecedor)
            s.data_solicitacao = datetime(1970, 1, 1)
        db.commit()

    def medir():
        with _contar_consultas() as consultas:
            r = client.get("/api/financeiro/pendencias", headers=headers)
        assert r.status_code == 200, r.text
        return len(consultas), r.json()["compras_para_aprovar"]["total"]

    pedidos(4)
    medir()  # a primeira leitura enche os caches de configuração
    poucas, total_antes = medir()
    pedidos(36)
    muitas, total_depois = medir()
    assert total_depois == total_antes + 18
    assert muitas == poucas, f"{poucas} consultas com 4 pedidos, {muitas} com 40"


def test_as_contas_financeiras_somam_todos_os_saldos_numa_consulta_so(client, db):
    headers = _usuario(db, "financeiro")

    # o razão é imutável (nem o teste apaga): as contas daqui ficam no banco de teste, inativas
    def novo(objeto):
        db.add(objeto)
        db.flush()
        return objeto

    receita = novo(PlanoDeContas(codigo_contabil=f"3.9.{uuid.uuid4().hex[:10]}", descricao_conta="Receita do tempo", tipo="Receita"))
    exercicio = db.query(Exercicio).first() or novo(Exercicio(ano=2098, status="Fechado"))
    numero = iter(range(900_000, 990_000))

    def conta(*movimentos):
        plano = novo(PlanoDeContas(codigo_contabil=f"1.9.{uuid.uuid4().hex[:10]}", descricao_conta="Banco do tempo", tipo="Ativo"))
        novo(ContaFinanceira(id_conta=plano.id_conta, tipo_conta_financeira="Banco", ativo=False))
        for tipo, valor in movimentos:
            lancamento = novo(LancamentoContabil(id_exercicio=exercicio.id_exercicio, numero_sequencial=next(numero), historico="Tempo", tipo_origem="TESTE"))
            contrario = contabilidade.CREDITO if tipo == contabilidade.DEBITO else contabilidade.DEBITO
            novo(PartidaContabil(id_lancamento=lancamento.id_lancamento, id_conta=plano.id_conta, tipo_partida=tipo, valor=Decimal(valor)))
            novo(PartidaContabil(id_lancamento=lancamento.id_lancamento, id_conta=receita.id_conta, tipo_partida=contrario, valor=Decimal(valor)))
        return plano.id_conta

    d, k = contabilidade.DEBITO, contabilidade.CREDITO
    esperados = {
        conta(): "0.00",  # sem movimento
        conta((d, "10.10"), (d, "0.20"), (k, "3.05")): "7.25",
        conta((d, "80"), (k, "80")): "0.00",  # estornado
        conta((k, "12.34")): "-12.34",
        conta(*[(d, "0.10")] * 3): "0.30",  # centavos exatos
    }
    db.commit()

    def medir():
        with _contar_consultas() as consultas:
            r = client.get("/api/contas-financeiras/", headers=headers)
        assert r.status_code == 200, r.text
        return len(consultas), r.json()

    medir()
    poucas, corpo = medir()
    saldos = {x["id_conta"]: x["saldo"] for x in corpo}
    for id_conta, saldo in esperados.items():
        assert Decimal(str(saldos[id_conta])) == Decimal(saldo)
        assert contabilidade.saldo_conta(db, id_conta) == Decimal(saldo)
    # todas as contas do banco de teste, e não só as daqui: igual à soma conta por conta, como era
    for id_conta, saldo in saldos.items():
        partidas = db.query(PartidaContabil.tipo_partida, PartidaContabil.valor).filter(PartidaContabil.id_conta == id_conta).all()
        assert Decimal(str(saldo)) == sum((v if t == d else -v for t, v in partidas), Decimal("0"))
    for _ in range(20):
        conta((d, "1"))
    db.commit()
    muitas, corpo = medir()
    assert len(corpo) == len(saldos) + 20
    assert muitas == poucas, f"{poucas} consultas antes de mais 20 contas, {muitas} depois"
