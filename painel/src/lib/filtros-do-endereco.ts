import { useCallback, useEffect, useRef } from 'react'
import { useLocation, useNavigationType, useSearchParams } from 'react-router'

// vai junto com cada troca feita aqui, para reconhecer no redesenho o que veio de fora
const ESCOLHA = 'escolha-de-filtro'

/**
 * v9.6w - os filtros de uma tela guardados no endereço (dá para copiar e mandar o link). `mudar` troca só as chaves pedidas; valor vazio ou nulo tira a
 * chave. Uma vez por tela: é aqui que se sabe qual é o endereço mais novo.
 *
 * O endereço que a tela lê só muda no redesenho: duas escolhas seguidas partiriam do mesmo endereço, e a segunda apagaria a primeira (vale também para a
 * busca, que espera a pessoa parar de digitar). Por isso cada escolha parte da ÚLTIMA escolha. Só o que vem de fora (voltar, avançar, o link do menu, outra
 * parte do painel que troca o endereço) entra pelo redesenho: a escolha daqui, que chega atrasada por ele, desfaria a mais nova.
 *
 * Limite: escolher um filtro no mesmo instante em que se volta, antes de a página anterior aparecer, ainda parte dos filtros da página de onde a pessoa saiu.
 */
export function useFiltrosDoEndereco() {
  const [filtros, setFiltros] = useSearchParams()
  const chegada = useNavigationType()
  const { state } = useLocation()
  const daqui = chegada === 'REPLACE' && state === ESCOLHA
  const maisNovo = useRef(filtros)
  useEffect(() => {
    if (!daqui) maisNovo.current = filtros
  }, [daqui, filtros])

  const mudar = useCallback(
    (novos: Record<string, string | null | undefined>) => {
      const proximo = new URLSearchParams(maisNovo.current)
      for (const [chave, valor] of Object.entries(novos)) {
        if (valor) proximo.set(chave, valor)
        else proximo.delete(chave)
      }
      maisNovo.current = proximo
      setFiltros(proximo, { replace: true, state: ESCOLHA })
    },
    [setFiltros],
  )
  return [filtros, mudar] as const
}
