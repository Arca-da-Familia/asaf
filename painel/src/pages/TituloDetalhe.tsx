import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router'

import { PageHeader } from '@/components/layout/PageHeader'
import { JanelaDaBaixa } from '@/components/titulos/BaixaDoTitulo'
import { DetalheDoTitulo } from '@/components/titulos/DetalheDoTitulo'
import { obterTitulo } from '@/lib/api'
import {
  CHAVE_DO_TITULO,
  ehEntrada,
  useEhCelular,
  type AbaDaBaixa,
} from '@/lib/titulos'

// v9.6d - a página do título (pedido do Presidente na rodada 7: "clicou no título, abre uma tela secundária"). "Dar baixa", "Ver Pix" e "Usar crédito"
// abrem a janela da baixa no computador e a tela própria da baixa no celular. Quem chega depois de criar ou baixar vê o aviso no alto.
export function TituloDetalhePage() {
  const { id } = useParams()
  const idTitulo = Number(id) || 0
  const navegar = useNavigate()
  const local = useLocation()
  const celular = useEhCelular()
  const [aviso, setAviso] = useState<string | null>(
    () => (local.state as { aviso?: string } | null)?.aviso ?? null,
  )
  const [janela, setJanela] = useState<AbaDaBaixa | null>(null)
  const [botaoQueAbriu, setBotaoQueAbriu] = useState<HTMLElement | null>(null)
  const {
    data: titulo,
    isError,
    error,
  } = useQuery({
    queryKey: CHAVE_DO_TITULO(idTitulo),
    queryFn: () => obterTitulo(idTitulo),
    enabled: idTitulo > 0,
  })

  const lista = !titulo
    ? { rotulo: 'Todos os títulos', href: '/financeiro/titulos' }
    : ehEntrada(titulo.tipo_titulo)
      ? { rotulo: 'Entradas', href: '/financeiro/entradas' }
      : { rotulo: 'Saídas', href: '/financeiro/saidas' }

  function abrir(aba: AbaDaBaixa) {
    if (celular) {
      navegar(
        `/financeiro/titulos/${idTitulo}/baixa${aba !== 'baixa' ? `?aba=${aba}` : ''}`,
      )
      return
    }
    setBotaoQueAbriu(document.activeElement as HTMLElement | null)
    setAviso(null)
    setJanela(aba)
  }

  return (
    <>
      <PageHeader
        titulo={`Título nº ${idTitulo || id}`}
        descricao={
          titulo
            ? ehEntrada(titulo.tipo_titulo)
              ? 'Uma entrada (a receber): os dados, de onde veio, as baixas e a Auditoria do Conselho Fiscal.'
              : 'Uma saída (a pagar): os dados, de onde veio, as baixas e a Auditoria do Conselho Fiscal.'
            : undefined
        }
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          lista,
          { rotulo: `Título nº ${idTitulo || id}` },
        ]}
      />
      {aviso && (
        <p
          role="status"
          className="mb-4 rounded-lg bg-verde-tinta px-3 py-2 text-sm text-foreground"
        >
          {aviso}
        </p>
      )}
      <section className="rounded-xl border border-border bg-card p-4 sm:p-6">
        {!idTitulo ? (
          <p role="alert" className="text-sm text-destructive">
            Título não encontrado.
          </p>
        ) : isError ? (
          <p role="alert" className="text-sm text-destructive">
            {(error as Error).message}
          </p>
        ) : !titulo ? (
          <p role="status" className="text-sm text-muted-foreground">
            Carregando o título…
          </p>
        ) : (
          <DetalheDoTitulo
            titulo={titulo}
            aoDarBaixa={() => abrir('baixa')}
            aoVerPix={() => abrir('pix')}
            aoUsarCredito={() => abrir('credito')}
          />
        )}
      </section>
      {janela && (
        <JanelaDaBaixa
          idTitulo={idTitulo}
          abaInicial={janela}
          aoFechar={() => setJanela(null)}
          aoConcluir={(mensagem) => {
            setAviso(mensagem)
            setJanela(null)
          }}
          devolverFoco={() => botaoQueAbriu}
        />
      )}
    </>
  )
}
