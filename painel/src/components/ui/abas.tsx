import {
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'

import { cn } from '@/lib/utils'

/**
 * v9.3c (pedido do Presidente, 05/11: telas compridas viram "submenus"/telas progressivas): abas acessíveis — a fileira de botões com
 * role="tablist", cada aba com aria-selected e o painel com role="tabpanel" ligado a ela. Setas ← → (e Home/End) andam entre as abas, como o leitor de
 * tela espera. Só o painel da aba escolhida é montado (menos coisa carregando de uma vez). Quem guarda a aba escolhida é quem usa (ex.: no endereço).
 */
export interface Aba {
  chave: string
  rotulo: string
  conteudo: ReactNode
}

export function Abas({
  abas,
  atual,
  aoMudar,
  rotulo,
  manterMontado = false,
}: {
  abas: readonly Aba[]
  atual: string
  aoMudar: (chave: string) => void
  /** nome da fileira para o leitor de tela */
  rotulo: string
  /** v9.3o: todas as abas ficam montadas (cada uma já carrega o seu dado ao abrir a tela) e só a escolhida aparece — para telas cujas partes
   * trabalham juntas (os relatórios do Financeiro). `'visitadas'`: só as que a pessoa já abriu ficam (o que ela preencheu numa não se perde ao
   * olhar a outra, e nada carrega antes da hora) */
  manterMontado?: boolean | 'visitadas'
}) {
  const id = useId()
  const fileira = useRef<HTMLDivElement>(null)
  const escolhida = abas.find((a) => a.chave === atual) ?? abas[0]
  const [visitadas, setVisitadas] = useState<readonly string[]>([])
  if (!escolhida) return null
  if (!visitadas.includes(escolhida.chave))
    setVisitadas([...visitadas, escolhida.chave])
  const montadas =
    manterMontado === true
      ? abas
      : abas.filter(
          (a) =>
            a === escolhida ||
            (manterMontado === 'visitadas' && visitadas.includes(a.chave)),
        )

  function teclado(e: KeyboardEvent<HTMLButtonElement>, indice: number) {
    let destino: number | null = null
    if (e.key === 'ArrowRight') destino = (indice + 1) % abas.length
    else if (e.key === 'ArrowLeft')
      destino = (indice - 1 + abas.length) % abas.length
    else if (e.key === 'Home') destino = 0
    else if (e.key === 'End') destino = abas.length - 1
    if (destino === null) return
    e.preventDefault()
    const alvo = abas[destino]
    if (!alvo) return
    aoMudar(alvo.chave)
    fileira.current
      ?.querySelectorAll<HTMLButtonElement>('[role="tab"]')
      [destino]?.focus()
  }

  return (
    <div>
      <div
        ref={fileira}
        role="tablist"
        aria-label={rotulo}
        className="flex flex-wrap gap-1 border-b border-border"
      >
        {abas.map((a, i) => {
          const ativa = a.chave === escolhida.chave
          return (
            <button
              key={a.chave}
              type="button"
              role="tab"
              id={`${id}-aba-${a.chave}`}
              aria-selected={ativa}
              aria-controls={`${id}-painel-${a.chave}`}
              tabIndex={ativa ? 0 : -1}
              onClick={() => aoMudar(a.chave)}
              onKeyDown={(e) => teclado(e, i)}
              className={cn(
                '-mb-px min-h-9 rounded-t-md border border-transparent px-3 py-1.5 text-sm font-medium',
                ativa
                  ? 'border-border border-b-card bg-card text-foreground'
                  : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {a.rotulo}
            </button>
          )
        })}
      </div>
      {montadas.map((a) => (
        <div
          key={a.chave}
          role="tabpanel"
          id={`${id}-painel-${a.chave}`}
          aria-labelledby={`${id}-aba-${a.chave}`}
          tabIndex={0}
          hidden={a.chave !== escolhida.chave}
          className="flex flex-col gap-6 pt-4"
        >
          {a.conteudo}
        </div>
      ))}
    </div>
  )
}
