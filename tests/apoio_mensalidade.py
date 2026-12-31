"""Só a mensalidade torna o associado inadimplente (decisão do Presidente, 30/12/2026): o teste que precisa de um inadimplente põe este plano no título vencido."""
from app.models.financeiro import PlanoDeContas, PlanoDeContribuicao


def id_de_um_plano(db) -> int:
    """Um plano desativado (não entra em nenhuma cobrança em lote), um só para todos os testes. Não confirma a transação."""
    existente = db.query(PlanoDeContribuicao.id_plano).filter(PlanoDeContribuicao.categoria == "Plano dos testes de inadimplência").scalar()
    if existente:
        return existente
    conta = PlanoDeContas(codigo_contabil="3.2.44", descricao_conta="Mensalidades dos testes de inadimplência", tipo="Receita")
    db.add(conta)
    db.flush()
    plano = PlanoDeContribuicao(categoria="Plano dos testes de inadimplência", descricao="Mensalidade", periodicidade="Mensal", dia_vencimento=10, id_conta_contabil=conta.id_conta, ativo=False)
    db.add(plano)
    db.flush()
    return plano.id_plano


def e_mensalidade(db, id_titulo: int) -> None:
    """O título lançado pela API passa a ser do plano, e a situação do associado é recalculada, como na geração da cobrança."""
    from app.models.financeiro import TituloFinanceiro
    from app.services.categoria_associado import recalcular_categoria_associado

    titulo = db.get(TituloFinanceiro, id_titulo)
    titulo.id_plano_contribuicao = id_de_um_plano(db)
    db.commit()
    recalcular_categoria_associado(db, titulo.id_associado)
