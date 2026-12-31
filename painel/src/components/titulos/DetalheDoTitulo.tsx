// v9.6d - o título aberto (pedido do Presidente: "clicou no título, abre uma tela secundária"): os dados, de quem, a categoria, a ORIGEM (mensalidade e
// competência, parcela de negociação, compra, reembolso, conta fixa, evento...), a nota fiscal (que pode ser anexada aqui), o histórico, as baixas
// (forma, data, conta e comprovante), a situação na Auditoria do Conselho Fiscal e as perguntas. Serve à página do título e ao painel ao lado da lista (com o menu do módulo recolhido).
import { Check, QrCode } from 'lucide-react'
import type { ReactNode } from 'react'

import { NotaFiscalDoTitulo } from '@/components/titulos/NotaFiscalDoTitulo'
import { SituacaoDoTitulo, TipoDoTitulo } from '@/components/titulos/pecas'
import { Button } from '@/components/ui/button'
import { urlArquivo, type TituloDetalhado } from '@/lib/api'
import { formatarData, formatarDia } from '@/lib/datas'
import { formatarReais } from '@/lib/lugares-da-visao-geral'
import { ehEntrada, useEhCelular } from '@/lib/titulos'
import { cn } from '@/lib/utils'

function Dado({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{rotulo}</dt>
      <dd className="text-sm text-foreground">{children}</dd>
    </div>
  )
}

const SITUACAO_NA_AUDITORIA: Record<string, string> = {
  Pendente: 'Ainda não auditado',
  Aprovado: 'Aprovado pelo Conselho Fiscal',
  Suspenso: 'Suspenso: há pergunta do Conselho sem resposta',
}

export function DetalheDoTitulo({
  titulo,
  aoDarBaixa,
  aoVerPix,
  aoUsarCredito,
  compacto = false,
}: {
  titulo: TituloDetalhado
  aoDarBaixa?: () => void
  aoVerPix?: () => void
  aoUsarCredito?: () => void
  /** no painel ao lado da lista: uma coluna só */
  compacto?: boolean
}) {
  const entrada = ehEntrada(titulo.tipo_titulo)
  const quem = titulo.associado?.nome ?? titulo.fornecedor?.razao_social
  const auditoria = titulo.auditoria
  const celular = useEhCelular()
  const largo = cn('min-h-11 sm:min-h-9', celular && 'w-full')
  // no computador, logo abaixo do nome do título; no celular, no fim dos dados e na largura toda (como nos dois desenhos)
  const botoes = titulo.pode_dar_baixa &&
    (aoDarBaixa || aoVerPix || aoUsarCredito) && (
      <div className="flex flex-wrap gap-2">
        {aoDarBaixa && (
          <Button type="button" onClick={aoDarBaixa} className={largo}>
            <Check aria-hidden="true" />
            Dar baixa
          </Button>
        )}
        {entrada && aoVerPix && (
          <Button
            type="button"
            variant="outline"
            onClick={aoVerPix}
            className={largo}
          >
            <QrCode aria-hidden="true" />
            {celular ? 'Ver Pix (copia e cola)' : 'Ver Pix'}
          </Button>
        )}
        {entrada &&
          aoUsarCredito &&
          titulo.associado &&
          titulo.credito_disponivel > 0 && (
            <Button
              type="button"
              variant="outline"
              onClick={aoUsarCredito}
              className={largo}
            >
              Aplicar crédito
            </Button>
          )}
      </div>
    )
  return (
    <article className="flex flex-col gap-5">
      {/* como no desenho do título aberto: as etiquetas, a descrição e quem à esquerda; o valor grande à direita (verde no que entra) */}
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <TipoDoTitulo tipo={titulo.tipo_titulo} />
            <SituacaoDoTitulo
              status={titulo.status}
              emAtraso={titulo.em_atraso}
            />
            <span className="text-xs text-muted-foreground">
              Título nº {titulo.id_titulo}
            </span>
          </div>
          <h2 className="text-xl font-bold text-foreground">
            {titulo.descricao}
          </h2>
          <p className="text-sm text-muted-foreground">
            {quem ? `${entrada ? 'De' : 'Para'} ${quem} · ` : ''}
            vence em {formatarDia(titulo.data_vencimento)}
          </p>
        </div>
        <p
          className={cn(
            'whitespace-nowrap text-2xl font-extrabold tabular-nums',
            entrada ? 'text-verde-texto' : 'text-foreground',
          )}
        >
          {formatarReais(titulo.valor_original)}
        </p>
      </header>

      {!celular && botoes}

      <dl
        className={cn(
          'grid gap-x-6 gap-y-3',
          compacto ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-2',
        )}
      >
        <Dado rotulo="Categoria">
          {titulo.categoria
            ? `${titulo.categoria.codigo_contabil} — ${titulo.categoria.descricao_conta}`
            : '—'}
        </Dado>
        <Dado rotulo="Vencimento">{formatarDia(titulo.data_vencimento)}</Dado>
        <Dado rotulo="Valor original">
          <span className="font-bold tabular-nums">
            {formatarReais(titulo.valor_original)}
          </span>
        </Dado>
        <Dado rotulo="Saldo">
          <span className="font-bold tabular-nums">
            {formatarReais(titulo.saldo_devedor)}
          </span>
        </Dado>
        <Dado rotulo={entrada ? 'Quem paga' : 'Quem recebe'}>
          {quem ?? 'Ninguém em especial'}
        </Dado>
        <Dado rotulo="Origem">
          <span className="font-medium">{titulo.origem.rotulo}</span>
          {titulo.origem.detalhe && (
            <span className="block text-muted-foreground">
              {titulo.origem.detalhe}
            </span>
          )}
        </Dado>
        <Dado rotulo="Lançado por">
          {[
            titulo.lancado_por,
            titulo.lancado_em ? formatarData(titulo.lancado_em) : null,
          ]
            .filter(Boolean)
            .join(' · ') || '—'}
        </Dado>
      </dl>

      <NotaFiscalDoTitulo key={titulo.id_titulo} titulo={titulo} />

      {titulo.lancamento_tardio && (
        <p className="rounded-lg bg-ouro-tinta p-3 text-sm text-foreground">
          Lançamento tardio: registrado {titulo.dias_ate_o_lancamento} dias
          depois do pagamento. O Conselho Fiscal vê esta marca na Auditoria.
        </p>
      )}

      {celular && botoes}

      <section aria-labelledby={`historico-${titulo.id_titulo}`}>
        <h3
          id={`historico-${titulo.id_titulo}`}
          className="mb-2 text-base font-bold"
        >
          Histórico deste título
        </h3>
        <ul className="flex flex-col gap-1 text-sm text-foreground">
          {titulo.historico.map((h, i) => (
            <li key={i}>
              <strong className="tabular-nums">{formatarDia(h.data)}</strong> ·{' '}
              {h.texto}
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby={`baixas-${titulo.id_titulo}`}>
        <h3
          id={`baixas-${titulo.id_titulo}`}
          className="mb-2 text-base font-bold"
        >
          Baixas
        </h3>
        {titulo.baixas.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nenhuma baixa ainda.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {titulo.baixas.map((b) => (
              <li
                key={b.id_lancamento}
                className="rounded-lg border border-border p-3 text-sm"
              >
                <p className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">
                    {formatarDia(b.data)} · {b.forma_pagamento ?? '—'}
                  </span>
                  <span className="font-bold tabular-nums">
                    {formatarReais(b.valor)}
                  </span>
                </p>
                <p className="text-muted-foreground">
                  {b.conta
                    ? `${b.tipo === 'credito' ? 'Crédito usado de' : entrada ? 'Entrou em' : 'Saiu de'} ${b.conta.codigo_contabil} — ${b.conta.descricao_conta}`
                    : '—'}
                  {b.destinacao ? ` · ${b.destinacao}` : ''} · lançamento nº{' '}
                  {b.numero_sequencial}
                </p>
                {b.comprovante && (
                  <a
                    href={urlArquivo(b.comprovante)}
                    target="_blank"
                    rel="noreferrer"
                    className="font-medium text-primary underline"
                  >
                    Ver comprovante
                  </a>
                )}
                {b.estornado && (
                  <p className="mt-1 font-medium text-foreground">
                    Estornada{b.motivo_estorno ? `: ${b.motivo_estorno}` : ''}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby={`auditoria-${titulo.id_titulo}`}>
        <h3
          id={`auditoria-${titulo.id_titulo}`}
          className="mb-2 text-base font-bold"
        >
          Auditoria do Conselho Fiscal
        </h3>
        <p className="text-sm text-foreground">
          {SITUACAO_NA_AUDITORIA[auditoria.situacao] ?? auditoria.situacao} (
          {auditoria.aprovacoes} de {auditoria.quorum}{' '}
          {auditoria.quorum === 1 ? 'aprovação' : 'aprovações'})
        </p>
        {auditoria.votos.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1 text-sm">
            {auditoria.votos.map((v, i) => (
              <li key={i} className="text-muted-foreground">
                {v.conselheiro ?? 'Conselheiro'}: {v.decisao}
                {v.observacao ? ` — ${v.observacao}` : ''}
                {v.data ? ` (${formatarData(v.data)})` : ''}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby={`perguntas-${titulo.id_titulo}`}>
        <h3
          id={`perguntas-${titulo.id_titulo}`}
          className="mb-2 text-base font-bold"
        >
          Perguntas do Conselho Fiscal
        </h3>
        {titulo.perguntas.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nenhuma pergunta.</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {titulo.perguntas.map((p) => (
              <li
                key={p.id_questionamento}
                className="rounded-lg border border-border p-3 text-sm"
              >
                <p className="font-medium text-foreground">{p.pergunta}</p>
                <p className="text-xs text-muted-foreground">
                  {p.status}
                  {p.data ? ` · ${formatarData(p.data)}` : ''}
                </p>
                {p.respostas.map((r, i) => (
                  <p
                    key={i}
                    className="mt-2 border-l-2 border-border pl-3 text-foreground"
                  >
                    {r.texto}
                  </p>
                ))}
              </li>
            ))}
          </ul>
        )}
      </section>
    </article>
  )
}
