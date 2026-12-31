import { Download } from 'lucide-react'
import { useState } from 'react'

import {
  ApiError,
  desfazerLote,
  importarLote,
  listarOpcoesLegado,
  verificarDuplicidade,
  type LinhaImportacao,
  type ResultadoImportacao,
  type VeredictoDuplicidade,
} from '@/lib/api'
import { hojeParaCampoDeData } from '@/lib/atendimentos'
import { formatarData } from '@/lib/datas'
import {
  CAMPOS_SISTEMA,
  aplicarMapeamento,
  apontarRepetidas,
  conferirLinha,
  dataDaPlanilha,
  planilhaModeloCsv,
  parseArquivoCsv,
  sugerirMapeamento,
  type ChaveCampoSistema,
  type MapeamentoColunas,
  type PlanilhaParseada,
} from '@/lib/importacao'
import { Button } from '@/components/ui/button'
import { PageHeader } from '@/components/layout/PageHeader'

type LinhaRevisada = Record<ChaveCampoSistema, string> & {
  /** O número da linha na planilha aberta. */
  numero: number
  erro: string | null
  /** Quem já está no cadastro com este CPF, ou com este nome e nascimento: a linha fica de fora. */
  jaCadastrado: string | null
  descartados: VeredictoDuplicidade['descartados']
}

const CONTATOS = [
  ['email_contato', 'E-mail'],
  ['telefone_whatsapp', 'Telefone'],
] as const

const PASSOS = [
  'Enviar arquivo',
  'Conferir colunas',
  'Revisar',
  'Confirmar',
] as const

const entra = (l: LinhaRevisada) => !l.erro && !l.jaCadastrado

/** O que vai acontecer com a linha, em palavras: o erro, quem já está no cadastro, o contato que não vale ou "Pronta". */
function SituacaoDaLinha({ linha }: { linha: LinhaRevisada }) {
  if (linha.erro) return <span className="text-destructive">{linha.erro}</span>
  if (linha.jaCadastrado)
    return (
      <span className="text-amber-700 dark:text-amber-400">
        Já está no cadastro ({linha.jaCadastrado}): fica de fora
      </span>
    )
  return (
    <>
      <span className="text-emerald-700 dark:text-emerald-400">Pronta</span>
      {CONTATOS.filter(([campo]) => linha.descartados.includes(campo)).map(
        ([campo, rotulo]) => (
          <span
            key={campo}
            className="block text-amber-700 dark:text-amber-400"
          >
            {rotulo} “{linha[campo]}” não vale: a pessoa entra sem ele
          </span>
        ),
      )}
    </>
  )
}

export function ImportarAssociadosPage() {
  const [passo, setPasso] = useState(0)
  const [erroGeral, setErroGeral] = useState<string | null>(null)
  const [carregando, setCarregando] = useState(false)

  const [planilha, setPlanilha] = useState<PlanilhaParseada | null>(null)
  const [mapeamento, setMapeamento] = useState<MapeamentoColunas>({})
  const [linhasRevisadas, setLinhasRevisadas] = useState<LinhaRevisada[]>([])
  const [resultado, setResultado] = useState<ResultadoImportacao | null>(null)
  const [desfeito, setDesfeito] = useState(false)

  function baixarModelo() {
    const blob = new Blob([planilhaModeloCsv()], {
      type: 'text/csv;charset=utf-8',
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'planilha-modelo-associados.csv'
    a.click()
    URL.revokeObjectURL(url)
  }

  async function aoSelecionarArquivo(e: React.ChangeEvent<HTMLInputElement>) {
    const arquivo = e.target.files?.[0]
    if (!arquivo) return
    setErroGeral(null)
    try {
      const parseada = await parseArquivoCsv(arquivo)
      if (parseada.linhas.length === 0) {
        setErroGeral('Arquivo vazio ou sem linhas reconhecidas.')
        return
      }
      setPlanilha(parseada)
      setMapeamento(sugerirMapeamento(parseada.cabecalhos))
      setPasso(1)
    } catch {
      setErroGeral(
        'Não foi possível ler o arquivo. Confira se a planilha foi salva como CSV.',
      )
    }
  }

  async function confirmarMapeamentoEValidar() {
    if (!planilha) return
    const faltando = CAMPOS_SISTEMA.filter(
      (c) => c.obrigatorio && !mapeamento[c.chave],
    )
    if (faltando.length > 0) {
      setErroGeral(
        `Escolha a coluna de: ${faltando.map((c) => c.rotulo).join(', ')}.`,
      )
      return
    }
    setErroGeral(null)
    setCarregando(true)
    try {
      const linhasMapeadas = aplicarMapeamento(planilha.linhas, mapeamento)
      const categorias = (await listarOpcoesLegado('categoria_associado'))
        .filter((o) => o.ativo)
        .map((o) => o.valor)
      const comValidacaoLocal = linhasMapeadas.map((linha) =>
        conferirLinha(linha, categorias, hojeParaCampoDeData()),
      )

      const linhasParaChecar = comValidacaoLocal
        .map((r, i) => ({ ...r.linha, indice: i, erro: r.erro }))
        .filter((r) => r.erro === null)
      const { resultados } = linhasParaChecar.length
        ? await verificarDuplicidade(
            linhasParaChecar.map((l) => ({
              nome_completo: l.nome_completo,
              cpf: l.cpf,
              email_contato: l.email_contato || undefined,
              telefone_whatsapp: l.telefone_whatsapp || undefined,
              data_nascimento: l.data_nascimento || undefined,
              data_admissao: l.data_admissao || undefined,
            })),
          )
        : { resultados: [] }
      const conferidas = new Map(
        linhasParaChecar.map((l, ordem) => [l.indice, resultados[ordem]]),
      )

      const revisadas: LinhaRevisada[] = comValidacaoLocal.map((r, i) => {
        const conferida = conferidas.get(i)
        return {
          ...r.linha,
          numero: planilha.numeros[i]!,
          erro: r.erro ?? conferida?.erro ?? null,
          jaCadastrado: conferida?.tipo
            ? (conferida.nome_encontrado ?? 'outra pessoa')
            : null,
          descartados: conferida?.descartados ?? [],
        }
      })
      const candidatas = revisadas.filter(entra)
      apontarRepetidas(candidatas).forEach((erro, i) => {
        candidatas[i]!.erro = erro
      })
      setLinhasRevisadas(revisadas)
      setPasso(2)
    } catch (e) {
      setErroGeral(
        `Não foi possível conferir as linhas. Nada foi gravado. ${e instanceof ApiError ? e.message : 'Tente de novo.'}`,
      )
    } finally {
      setCarregando(false)
    }
  }

  async function confirmarImportacao() {
    setCarregando(true)
    setErroGeral(null)
    try {
      const contato = (
        l: LinhaRevisada,
        campo: (typeof CONTATOS)[number][0],
      ) => (l.descartados.includes(campo) ? undefined : l[campo] || undefined)
      const linhas: LinhaImportacao[] = prontas.map((l) => ({
        nome_completo: l.nome_completo,
        cpf: l.cpf,
        email_contato: contato(l, 'email_contato'),
        telefone_whatsapp: contato(l, 'telefone_whatsapp'),
        data_nascimento: l.data_nascimento || undefined,
        data_admissao: l.data_admissao || undefined,
        categoria: l.categoria,
        resolucao: 'nova',
      }))
      const resposta = await importarLote(linhas)
      setResultado(resposta)
      setPasso(3)
    } catch (e) {
      // a recusa do servidor vem com a posição da linha no que foi enviado; a pessoa precisa da linha da planilha
      const recusas = (e instanceof ApiError ? e.errosCampos : []).map(
        ({ campo, mensagem }) => {
          const linha = prontas[Number(campo.split('.')[1])]
          return linha ? `Linha ${linha.numero}: ${mensagem}` : mensagem
        },
      )
      // sem resposta do servidor, não dá para afirmar que nada foi gravado
      setErroGeral(
        e instanceof ApiError && e.status < 500
          ? `Nada foi gravado. ${recusas.join(' ') || e.message}`
          : 'O servidor não confirmou a importação. Veja na lista de associados se as pessoas entraram antes de tentar de novo.',
      )
    } finally {
      setCarregando(false)
    }
  }

  async function desfazerImportacao() {
    if (!resultado) return
    setCarregando(true)
    try {
      await desfazerLote(resultado.id_lote)
      setDesfeito(true)
    } catch {
      setErroGeral('Não foi possível desfazer a importação. Tente de novo.')
    } finally {
      setCarregando(false)
    }
  }

  const prontas = linhasRevisadas.filter(entra)
  const deFora = linhasRevisadas.length - prontas.length
  const semEntrada = prontas.filter((l) => !l.data_admissao).length

  return (
    <>
      <PageHeader
        titulo="Importar associados"
        descricao="Cadastre várias pessoas de uma vez a partir de uma planilha. Nada é gravado antes de você conferir e confirmar."
        trilha={[
          { rotulo: 'Início', href: '/' },
          { rotulo: 'Associados', href: '/associados' },
          { rotulo: 'Importar' },
        ]}
      />

      {/* v9.3a: 2 colunas no celular (4 lado a lado partiam as palavras: "Confi/rmar"), 4 no computador */}
      <div className="mb-6 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        {PASSOS.map((nome, i) => (
          <div
            key={nome}
            className={`rounded-md border px-3 py-2 text-center ${
              i === passo
                ? 'border-primary bg-primary/10 font-semibold'
                : 'border-border text-muted-foreground'
            }`}
          >
            {i + 1}. {nome}
          </div>
        ))}
      </div>

      {erroGeral && (
        <p
          role="alert"
          className="mb-4 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
        >
          {erroGeral}
        </p>
      )}

      {passo === 0 && (
        <section className="rounded-xl border border-border bg-card p-6">
          {/* v9.5d (pedido do Presidente): a planilha modelo, para preencher no formato certo antes de importar */}
          <div className="mb-5 flex flex-col gap-3 rounded-xl border border-border bg-azul-tinta p-4 sm:flex-row sm:items-center">
            <div className="flex-1 text-sm">
              <p className="font-bold text-azul-texto">
                Comece pela planilha modelo
              </p>
              <p className="mt-1 text-foreground">
                Ela já vem com as colunas que o sistema reconhece: Nome
                completo, CPF, E-mail, Telefone, Data de nascimento (como
                22/07/1975), Categoria (Efetivo, Contribuinte ou Fundador) e
                Data de entrada (o dia em que a pessoa entrou na associação; em
                branco, vale hoje). Preencha uma pessoa por linha e salve como
                CSV.
              </p>
            </div>
            <Button type="button" variant="outline" onClick={baixarModelo}>
              <Download className="mr-2 h-4 w-4" />
              Baixar planilha modelo
            </Button>
          </div>
          <p className="mb-4 text-sm text-muted-foreground">
            Escolha a planilha salva como CSV, com os nomes das colunas na
            primeira linha. No Excel: Arquivo, Salvar como, tipo "CSV" (qualquer
            um dos que aparecem). Nas Planilhas do Google: Arquivo, Fazer
            download, "Valores separados por vírgula".
          </p>
          <input
            type="file"
            aria-label="Planilha em CSV"
            accept=".csv,text/csv"
            onChange={aoSelecionarArquivo}
          />
        </section>
      )}

      {passo === 1 && planilha && (
        <section className="rounded-xl border border-border bg-card p-6">
          <p className="mb-4 text-sm text-muted-foreground">
            {planilha.linhas.length} linha(s) encontrada(s). Confira de qual
            coluna da planilha vem cada informação.
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            {CAMPOS_SISTEMA.map((campo) => (
              <div key={campo.chave}>
                <label
                  htmlFor={`map_${campo.chave}`}
                  className="text-sm font-medium"
                >
                  {campo.rotulo}{' '}
                  {campo.obrigatorio && (
                    <span className="text-destructive">*</span>
                  )}
                </label>
                <select
                  id={`map_${campo.chave}`}
                  value={mapeamento[campo.chave] ?? ''}
                  onChange={(e) =>
                    setMapeamento((m) => ({
                      ...m,
                      [campo.chave]: e.target.value || undefined,
                    }))
                  }
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">— não tem na planilha —</option>
                  {planilha.cabecalhos.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </div>
          <Button
            className="mt-6"
            onClick={confirmarMapeamentoEValidar}
            disabled={carregando}
          >
            {carregando ? 'Conferindo…' : 'Continuar'}
          </Button>
        </section>
      )}

      {passo === 2 && (
        <section className="rounded-xl border border-border bg-card p-6">
          <p className="mb-4 text-sm text-muted-foreground">
            {prontas.length} de {linhasRevisadas.length} linha(s) prontas para
            entrar.
            {deFora > 0 &&
              ` ${deFora} fica(m) de fora: corrija na planilha e envie de novo, ou continue sem ela(s).`}
          </p>
          {semEntrada > 0 && (
            <p className="mb-4 rounded-md border border-border bg-azul-tinta px-3 py-2 text-sm">
              {semEntrada} pessoa(s) sem a data de entrada: ficará a de hoje (
              {formatarData(hojeParaCampoDeData())}), e a contribuição só é
              cobrada a partir deste mês. Quem já era associado antes precisa da
              data certa na planilha.
            </p>
          )}
          <div className="relative max-h-[28rem] overflow-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted">
                <tr>
                  <th className="p-2 text-left">Linha</th>
                  <th className="p-2 text-left">Nome</th>
                  <th className="p-2 text-left">CPF</th>
                  <th className="p-2 text-left">Categoria</th>
                  <th className="p-2 text-left">Entrada</th>
                  <th className="p-2 text-left">Situação</th>
                </tr>
              </thead>
              <tbody>
                {linhasRevisadas.map((l) => (
                  <tr key={l.numero} className="border-t border-border">
                    <td className="p-2 text-muted-foreground">{l.numero}</td>
                    <td className="p-2">{l.nome_completo}</td>
                    <td className="p-2 font-mono">{l.cpf}</td>
                    <td className="p-2">{l.categoria}</td>
                    <td className="p-2">
                      {dataDaPlanilha(l.data_admissao) || 'hoje'}
                    </td>
                    <td className="p-2">
                      <SituacaoDaLinha linha={l} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-6 flex gap-3">
            <Button variant="outline" onClick={() => setPasso(1)}>
              Voltar
            </Button>
            <Button onClick={() => setPasso(3)} disabled={prontas.length === 0}>
              Continuar
            </Button>
          </div>
        </section>
      )}

      {passo === 3 && !resultado && (
        <section className="rounded-xl border border-border bg-card p-6">
          <h2 className="font-semibold">Confirmar importação</h2>
          <p className="mt-2 text-sm text-muted-foreground">
            <strong>{prontas.length}</strong> pessoa(s) serão cadastradas.{' '}
            <strong>{deFora}</strong> linha(s) ficam de fora, por erro ou porque
            a pessoa já está no cadastro ou se repete na planilha.
          </p>
          <div className="mt-6 flex gap-3">
            <Button variant="outline" onClick={() => setPasso(2)}>
              Voltar
            </Button>
            <Button onClick={confirmarImportacao} disabled={carregando}>
              {carregando ? 'Importando…' : 'Confirmar importação'}
            </Button>
          </div>
        </section>
      )}

      {passo === 3 && resultado && (
        <section className="rounded-xl border border-border bg-card p-6">
          <h2 className="font-semibold">Importação concluída</h2>
          <p className="mt-2 text-sm">
            {resultado.criados} criado(s),{' '}
            {linhasRevisadas.length - resultado.criados} de fora.
          </p>
          {resultado.erros.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-sm text-destructive">
              {resultado.erros.map((e) => (
                <li key={e.indice}>
                  Linha {prontas[e.indice]?.numero}: {e.motivo}
                </li>
              ))}
            </ul>
          )}
          <p className="mt-4 text-xs text-muted-foreground">
            Importação nº {resultado.id_lote}
          </p>
          {desfeito ? (
            <p className="mt-2 text-sm text-emerald-700 dark:text-emerald-400">
              Importação desfeita: as pessoas cadastradas por ela foram
              retiradas.
            </p>
          ) : (
            resultado.criados > 0 && (
              <Button
                variant="destructive"
                className="mt-4"
                onClick={desfazerImportacao}
                disabled={carregando}
              >
                {carregando ? 'Desfazendo…' : 'Desfazer esta importação'}
              </Button>
            )
          )}
        </section>
      )}
    </>
  )
}
