import { useQuery } from '@tanstack/react-query'
import { QrCode } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { PageHeader } from '@/components/layout/PageHeader'
import {
  CabecalhoDaBaixa,
  CreditoDoTitulo,
  FormularioDaBaixa,
  PixDoTitulo,
} from '@/components/titulos/BaixaDoTitulo'
import { Button } from '@/components/ui/button'
import { obterTitulo } from '@/lib/api'
import { abasDoTitulo, CHAVE_DO_TITULO, ehEntrada } from '@/lib/titulos'
import { cn } from '@/lib/utils'

// v9.6d - a baixa no celular (escolha do Presidente, `fin-baixa`, celular op1 "Tela própria, botão no fim"): o título no alto, "Ver Pix" e "Usar
// crédito" logo abaixo dele (o crédito só quando há), os campos um embaixo do outro e "Confirmar baixa" no fim do formulário, longe da borda de baixo.
// Também abre no computador, se alguém usar o endereço (`/financeiro/titulos/12/baixa`).
export function TituloBaixaPage() {
  const { id } = useParams()
  const idTitulo = Number(id) || 0
  const navegar = useNavigate()
  const [filtros, setFiltros] = useSearchParams()
  const aba = filtros.get('aba')
  const {
    data: titulo,
    isError,
    error,
  } = useQuery({
    queryKey: CHAVE_DO_TITULO(idTitulo),
    queryFn: () => obterTitulo(idTitulo),
    enabled: idTitulo > 0,
  })
  const paginaDoTitulo = `/financeiro/titulos/${idTitulo}`
  const abas = titulo ? abasDoTitulo(titulo) : []
  const mostrando = aba === 'pix' || aba === 'credito' ? aba : null
  const lista =
    titulo && !ehEntrada(titulo.tipo_titulo)
      ? { rotulo: 'Saídas', href: '/financeiro/saidas' }
      : { rotulo: 'Entradas', href: '/financeiro/entradas' }

  function concluir(mensagem: string) {
    navegar(paginaDoTitulo, { state: { aviso: mensagem } })
  }

  function alternar(qual: 'pix' | 'credito') {
    setFiltros(mostrando === qual ? {} : { aba: qual }, { replace: true })
  }

  return (
    <>
      <PageHeader
        titulo="Dar baixa"
        descricao="Registre que o dinheiro entrou ou saiu."
        trilha={[
          { rotulo: 'Financeiro', href: '/financeiro' },
          lista,
          { rotulo: `Título nº ${idTitulo || id}`, href: paginaDoTitulo },
          { rotulo: 'Dar baixa' },
        ]}
      />
      <section className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 sm:p-6">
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
        ) : !titulo.pode_dar_baixa ? (
          <>
            <CabecalhoDaBaixa titulo={titulo} />
            <p className="text-sm text-foreground">
              Este título está {titulo.status.toLowerCase()}: não há baixa a
              dar.
            </p>
            <Button asChild variant="outline" className="min-h-11 sm:min-h-9">
              <Link to={paginaDoTitulo}>Voltar ao título</Link>
            </Button>
          </>
        ) : (
          <>
            <CabecalhoDaBaixa titulo={titulo} />
            {(abas.includes('pix') || abas.includes('credito')) && (
              <div className="flex gap-2">
                {abas.includes('pix') && (
                  <Button
                    type="button"
                    variant="outline"
                    aria-expanded={mostrando === 'pix'}
                    onClick={() => alternar('pix')}
                    className={cn('min-h-11 flex-1 sm:min-h-9')}
                  >
                    <QrCode aria-hidden="true" />
                    Ver Pix
                  </Button>
                )}
                {abas.includes('credito') && (
                  <Button
                    type="button"
                    variant="outline"
                    aria-expanded={mostrando === 'credito'}
                    onClick={() => alternar('credito')}
                    className="min-h-11 flex-1 sm:min-h-9"
                  >
                    Usar crédito
                  </Button>
                )}
              </div>
            )}
            {mostrando === 'pix' && abas.includes('pix') && (
              <PixDoTitulo idTitulo={titulo.id_titulo} />
            )}
            {mostrando === 'credito' && abas.includes('credito') && (
              <CreditoDoTitulo titulo={titulo} aoConcluir={concluir} />
            )}
            <FormularioDaBaixa
              titulo={titulo}
              naPagina
              aoConcluir={concluir}
              aoCancelar={() => navegar(paginaDoTitulo)}
            />
          </>
        )}
      </section>
    </>
  )
}
