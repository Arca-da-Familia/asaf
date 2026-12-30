import { useCallback, useEffect, useRef } from 'react'
import { useNavigationType, useSearchParams } from 'react-router'

/**
 * v9.6w - os filtros de uma tela guardados no endereço (dá para copiar e mandar o link). `mudar` troca só as chaves pedidas; valor vazio ou nulo tira a
 * chave. Uma vez por tela: é aqui que se sabe qual é o endereço mais novo.
 *
 * O endereço que a tela lê só muda no redesenho: duas escolhas seguidas partiriam do mesmo endereço, e a segunda apagaria a primeira (vale também para a
 * busca, que espera a pessoa parar de digitar). Por isso cada escolha parte da ÚLTIMA escolha. As daqui são sempre REPLACE; só o que vem de fora (voltar,
 * avançar, o link do menu) entra pelo redesenho, que chega atrasado e desfaria a escolha mais nova.
 */
export function useFiltrosDoEndereco() {
  const [filtros, setFiltros] = useSearchParams()
  const chegada = useNavigationType()
  const maisNovo = useRef(filtros)
  useEffect(() => {
    if (chegada !== 'REPLACE') maisNovo.current = filtros
  }, [chegada, filtros])

  const mudar = useCallback(
    (novos: Record<string, string | null | undefined>) => {
      const proximo = new URLSearchParams(maisNovo.current)
      for (const [chave, valor] of Object.entries(novos)) {
        if (valor) proximo.set(chave, valor)
        else proximo.delete(chave)
      }
      maisNovo.current = proximo
      setFiltros(proximo, { replace: true })
    },
    [setFiltros],
  )
  return [filtros, mudar] as const
}
