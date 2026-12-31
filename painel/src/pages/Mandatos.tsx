import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { z } from 'zod'

import { ConfirmDialog } from '@/components/feedback/ConfirmDialog'
import { ErroCampo, FormShell } from '@/components/forms/FormShell'
import { PageHeader } from '@/components/layout/PageHeader'
import { DeclaracaoDeRenuncia } from '@/components/mandatos/DeclaracaoDeRenuncia'
import { FotoDaDiretoria } from '@/components/mandatos/FotoDaDiretoria'
import { TrocaDoPresidente } from '@/components/mandatos/TrocaDoPresidente'
import { Button } from '@/components/ui/button'
import {
  criarMandato,
  declararConflitoInteresse,
  encerrarConflitoInteresse,
  encerrarMandato,
  listarAssociados,
  listarConflitosInteresse,
  listarMandatos,
  listarMandatosVencendo,
  listarOpcoesCatalogo,
  type AssociadoListagem,
  type Mandato,
} from '@/lib/api'
import { hojeParaCampoDeData } from '@/lib/atendimentos'
import { formatarData, formatarDia } from '@/lib/datas'
import {
  declaracaoConflitoCriarSchema,
  mandatoCriarSchema,
  mandatoEncerrarSchema,
} from '@/lib/schemas'
import { useMe } from '@/lib/use-me'

// v2.5.5 (FASE 2.5 - Painel) - Mandatos/órgãos (backend v2.1) e conflito de interesse (Art. 20,
// §único) nunca tiveram tela própria: só apareciam embutidos dentro da conclusão de uma
// deliberação de "Eleição" (Ata.tsx, v2.5.4). Esta tela cobre o resto do ciclo de vida -
// registrar posse fora de uma eleição (ex.: recomposição por vacância, Art. 26), encerrar
// mandato antecipadamente e declarar/encerrar conflito de interesse - sem duplicar nenhuma
// regra que o backend já valida.
// v9.6t (decisão do Presidente, 25/11/2026) - quem registra e encerra mandato é o Presidente ou o 1º Secretário em exercício: o servidor diz quem é em
// `permissoes` (`registrar_mandatos`), e os botões só aparecem para eles. O mandato do Presidente só se encerra com quem assume no mesmo ato.
const VICE_PRESIDENTES = ['VICE_PRESIDENTE', 'VICE_PRESIDENTE_2']

function daPresidencia(m: Mandato) {
  return (
    m.orgao_codigo === 'DIRETORIA_EXECUTIVA' && m.cargo_codigo === 'PRESIDENTE'
  )
}

type DadosDoMandato = z.infer<typeof mandatoCriarSchema>

const REGISTRADORES = ['PRESIDENTE', 'SECRETARIO', 'VICE_SECRETARIO']

/** Os cargos da Diretoria em exercício que registram mandatos (a mesma regra do servidor, `pode_registrar_mandatos`). */
const registradoresEmExercicio = (mandatos: Mandato[]) =>
  mandatos.filter(
    (m) =>
      m.vigente &&
      m.orgao_codigo === 'DIRETORIA_EXECUTIVA' &&
      REGISTRADORES.includes(m.cargo_codigo),
  )

/** Com esta posse, quem está registrando deixa de poder registrar? Acontece na primeira carga (quem registra não tem cargo), com o 2º Secretário que
 * registra o 1º e com quem registra o próprio sucessor no dia em que o seu mandato termina. O mandato que já terminou é só histórico; sem a data do fim, a tela avisa por garantia. */
function deixaDeRegistrar(
  dados: DadosDoMandato,
  mandatos: Mandato[],
  idDeQuemRegistra: number | null | undefined,
): boolean {
  if (
    dados.orgao_codigo !== 'DIRETORIA_EXECUTIVA' ||
    !REGISTRADORES.includes(dados.cargo_codigo) ||
    (dados.data_fim_previsto &&
      dados.data_fim_previsto <= hojeParaCampoDeData())
  )
    return false
  const meus = registradoresEmExercicio(mandatos)
    .filter((m) => m.id_associado === idDeQuemRegistra)
    .filter(
      (m) =>
        m.cargo_codigo !== dados.cargo_codigo ||
        m.data_fim_previsto.slice(0, 10) !== dados.data_inicio,
    )
    .map((m) => m.cargo_codigo)
  if (meus.length === 0) return true
  return (
    meus.every((c) => c === 'VICE_SECRETARIO') &&
    dados.cargo_codigo === 'SECRETARIO'
  )
}

function ConfirmarQuePassaAdiante({
  dados,
  mandatos,
  associados,
  onResposta,
}: {
  dados: DadosDoMandato
  mandatos: Mandato[]
  associados: AssociadoListagem[]
  onResposta: (registrar: boolean) => void
}) {
  const pessoa = associados.find((a) => a.id_associado === dados.id_associado)
  const nome = pessoa?.nome_completo ?? 'a pessoa escolhida'
  const semAcesso = pessoa?.tem_acesso === false
  const desligada = pessoa?.status_arrolamento === 'Desligado'
  const comCargo = registradoresEmExercicio(mandatos)
  const desde =
    dados.data_inicio > hojeParaCampoDeData()
      ? `A partir de ${formatarDia(dados.data_inicio)}`
      : 'A partir deste registro'
  return (
    <ConfirmDialog
      aberto
      onAbertoChange={(aberto) => !aberto && onResposta(false)}
      titulo="Você vai deixar de registrar mandatos"
      descricao={
        <>
          {desde}, quem registra e encerra mandatos é {nome}, e você deixa de
          poder.
          <span className="mt-2 block">
            {desligada
              ? `${nome} não entra no sistema: o cadastro está como Desligado. Cancele e, em Associados, use "Readmitir associado" antes.`
              : semAcesso
                ? `${nome} ainda não tem acesso ao sistema. Cancele e, em Associados, use "Conceder acesso" antes.`
                : `Confira se ${nome} já entrou no sistema, trocou a senha provisória e cadastrou o segundo passo do login.`}
          </span>
          {comCargo.length === 0 && (
            <span className="mt-2 block">
              A ordem certa: primeiro os Vice-Presidentes, os Tesoureiros e o
              Conselho Fiscal; por último, o 1º Secretário (ou o Presidente, se
              o 1º Secretário for você). Quem ficou por último entra no sistema
              e registra os que faltam.
            </span>
          )}
        </>
      }
      rotuloConfirmar="Registrar mesmo assim"
      onConfirmar={() => onResposta(true)}
    />
  )
}

const TROCA_PEDIDA =
  'Pedido de troca do Presidente feito. Ele está no alto desta tela e só vale depois que outra pessoa da Diretoria confirmar.'

function BlocoEncerrarMandato({
  mandato: aEncerrar,
  mandatos,
  associados,
  onFechar,
  onEncerrado,
}: {
  mandato: Mandato
  mandatos: Mandato[]
  associados: AssociadoListagem[]
  onFechar: () => void
  onEncerrado: (resposta: Awaited<ReturnType<typeof encerrarMandato>>) => void
}) {
  const queryClient = useQueryClient()
  const vices = new Set(
    mandatos
      .filter((m) => m.vigente && m.orgao_codigo === aEncerrar.orgao_codigo)
      .filter((m) => VICE_PRESIDENTES.includes(m.cargo_codigo))
      .map((m) => m.id_associado),
  )
  const encerrar = useMutation({
    mutationFn: (v: z.infer<typeof mandatoEncerrarSchema>) =>
      encerrarMandato(aEncerrar.id_mandato, v),
    onSuccess: (mandato) => {
      queryClient.invalidateQueries({ queryKey: ['mandatos'] })
      queryClient.invalidateQueries({ queryKey: ['troca-do-presidente'] })
      queryClient.invalidateQueries({ queryKey: ['mandatos-vencendo'] })
      // o bloco fecha ao encerrar, então o aviso da vacância (Art. 26) sobe para a tela em vez de morrer junto com ele
      onEncerrado(mandato)
      onFechar()
    },
  })

  return (
    <FormShell<z.infer<typeof mandatoEncerrarSchema>>
      schema={mandatoEncerrarSchema}
      defaultValues={{
        motivo: 'Renúncia',
        referencia_ato: '',
        quem_assume: daPresidencia(aEncerrar)
          ? { forma: 'INTERINO', id_associado: 0, data_fim_previsto: '' }
          : undefined,
      }}
      onSubmit={(v) => encerrar.mutateAsync(v)}
      className="mt-2 v3-space-y-2 rounded-md border border-border bg-muted/20 p-3"
    >
      {(form) => (
        <>
          <select
            {...form.register('motivo')}
            aria-label="Motivo do encerramento"
            className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
          >
            <option value="Renúncia">Renúncia</option>
            <option value="Destituição">Destituição</option>
            <option value="Impedimento temporário">
              Impedimento temporário
            </option>
          </select>
          <input
            {...form.register('referencia_ato')}
            placeholder="Referência do ato (opcional)"
            className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
          />
          {daPresidencia(aEncerrar) && (
            <div className="grid gap-2 sm:grid-cols-2">
              <p className="text-sm sm:col-span-2">
                A Presidência não fica vaga: informe quem assume no mesmo ato. A
                troca só vale depois que outra pessoa da Diretoria confirmar.
              </p>
              <div>
                <select
                  {...form.register('quem_assume.forma', {
                    onChange: () =>
                      form.setValue('quem_assume.id_associado', 0),
                  })}
                  aria-label="Como assume a Presidência"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="INTERINO">
                    Vice-Presidente, interinamente
                  </option>
                  <option value="ELEITO">Novo Presidente eleito</option>
                </select>
              </div>
              <div>
                <select
                  {...form.register('quem_assume.id_associado')}
                  aria-label="Quem assume a Presidência"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="0">Selecione quem assume…</option>
                  {associados
                    .filter(
                      (a) =>
                        a.id_associado !== aEncerrar.id_associado &&
                        (form.watch('quem_assume.forma') === 'ELEITO' ||
                          vices.has(a.id_associado)),
                    )
                    .map((a) => (
                      <option key={a.id_associado} value={a.id_associado}>
                        {a.nome_completo}
                      </option>
                    ))}
                </select>
                <ErroCampo
                  mensagem={
                    form.formState.errors.quem_assume?.id_associado?.message
                  }
                />
              </div>
              <div className="sm:col-span-2">
                <label className="text-sm font-medium">
                  Fim do mandato de quem assume (opcional)
                </label>
                <input
                  type="date"
                  {...form.register('quem_assume.data_fim_previsto')}
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  Em branco: o interino vai até o fim do mandato de quem sai; o
                  eleito, pela duração padrão do mandato.
                </p>
              </div>
            </div>
          )}
          <p className="text-xs text-muted-foreground">
            Quem fica sem nenhum mandato tem a foto do site apagada junto: a
            foto só existe enquanto há mandato.
          </p>
          <div className="flex gap-2">
            <Button type="submit" size="sm" disabled={encerrar.isPending}>
              {encerrar.isPending
                ? 'Enviando…'
                : daPresidencia(aEncerrar)
                  ? 'Pedir a troca'
                  : 'Confirmar encerramento'}
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onFechar}
            >
              Cancelar
            </Button>
          </div>
        </>
      )}
    </FormShell>
  )
}

function BlocoMandatos({ daGovernanca }: { daGovernanca: boolean }) {
  const [apenasVigentes, setApenasVigentes] = useState(true)
  const [idParaEncerrar, setIdParaEncerrar] = useState<number | null>(null)
  const [mostrarNovo, setMostrarNovo] = useState(false)
  const [aviso, setAviso] = useState<string | null>(null)
  const [avisoDaFoto, setAvisoDaFoto] = useState(false)
  const [aConfirmar, setAConfirmar] = useState<{
    dados: DadosDoMandato
    responder: (registrar: boolean) => void
  } | null>(null)
  const { data: eu } = useMe()
  const registra = !!eu?.permissoes.includes('registrar_mandatos')
  const queryClient = useQueryClient()

  const { data: mandatos, isLoading: carregandoMandatos } = useQuery({
    queryKey: ['mandatos', apenasVigentes],
    queryFn: () => listarMandatos({ apenasVigentes }),
  })
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
  })
  const { data: orgaos } = useQuery({
    queryKey: ['opcoes-catalogo', 'orgao_direcao'],
    queryFn: () => listarOpcoesCatalogo('orgao_direcao'),
  })
  const { data: cargos } = useQuery({
    queryKey: ['opcoes-catalogo', 'titulo_cargo'],
    queryFn: () => listarOpcoesCatalogo('titulo_cargo'),
  })

  const nomesPorId = new Map(
    (associados ?? []).map((a) => [a.id_associado, a.nome_completo]),
  )
  const rotuloOrgao = new Map((orgaos ?? []).map((o) => [o.codigo, o.rotulo]))
  const rotuloCargo = new Map((cargos ?? []).map((o) => [o.codigo, o.rotulo]))

  // A foto no site é da PESSOA, não do mandato: quem tem dois mandatos vigentes ganha o bloco "Foto no site" uma vez só
  // (no primeiro da lista), senão a mesma foto apareceria duplicada.
  const mandatoDaFoto = new Map<number, number>()
  for (const m of mandatos ?? []) {
    if (m.vigente && !mandatoDaFoto.has(m.id_associado))
      mandatoDaFoto.set(m.id_associado, m.id_mandato)
  }

  const criar = useMutation({
    // Campos opcionais em branco chegam do formulário como '' (react-hook-form nunca deixa
    // undefined um input registrado) - backend espera ausência do campo (ou null), não uma
    // string vazia tentando virar data (mesmo padrão já usado em BlocoPauta::criarItemPauta).
    mutationFn: (v: DadosDoMandato) =>
      criarMandato({
        ...v,
        data_fim_previsto: v.data_fim_previsto || undefined,
        ato_origem: v.ato_origem || undefined,
      }),
    onSuccess: (resposta) => {
      setAviso('troca_pedida' in resposta ? TROCA_PEDIDA : null)
      queryClient.invalidateQueries({ queryKey: ['mandatos'] })
      queryClient.invalidateQueries({ queryKey: ['troca-do-presidente'] })
      queryClient.invalidateQueries({ queryKey: ['me'] }) // v9.6t: na primeira carga, a posse do Presidente ou do Secretário tira de quem carrega
      setMostrarNovo(false)
    },
  })

  async function registrarMandato(dados: DadosDoMandato) {
    if (deixaDeRegistrar(dados, mandatos ?? [], eu?.id_associado)) {
      const registrar = await new Promise<boolean>((responder) =>
        setAConfirmar({ dados, responder }),
      )
      setAConfirmar(null)
      if (!registrar) return
    }
    await criar.mutateAsync(dados)
  }

  return (
    <section className="rounded-xl border border-border bg-card p-6">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-semibold">Mandatos por órgão e cargo</h2>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1 text-sm text-muted-foreground">
            <input
              type="checkbox"
              checked={apenasVigentes}
              onChange={(e) => setApenasVigentes(e.target.checked)}
            />
            Só vigentes
          </label>
          {registra && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setMostrarNovo((v) => !v)}
            >
              {mostrarNovo ? 'Cancelar' : 'Registrar mandato'}
            </Button>
          )}
        </div>
      </div>

      {eu && !registra && (
        <p className="mb-3 text-sm text-muted-foreground">
          Só o Presidente e o 1º Secretário em exercício registram e encerram
          mandatos (o 2º Secretário, quando não há 1º Secretário em exercício).
        </p>
      )}

      {registra && mostrarNovo && (
        <FormShell<z.infer<typeof mandatoCriarSchema>>
          schema={mandatoCriarSchema}
          defaultValues={{
            id_associado: 0,
            orgao_codigo: '',
            cargo_codigo: '',
            data_inicio: '',
            data_fim_previsto: '',
            ato_origem: '',
          }}
          onSubmit={registrarMandato}
          className="mb-4 grid gap-2 rounded-md border border-border p-3 sm:grid-cols-2"
        >
          {(form) => (
            <>
              <div>
                <select
                  {...form.register('id_associado')}
                  aria-label="Associado"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="0">Selecione o associado…</option>
                  {(associados ?? []).map((a) => (
                    <option key={a.id_associado} value={a.id_associado}>
                      {a.nome_completo}
                    </option>
                  ))}
                </select>
                <ErroCampo
                  mensagem={form.formState.errors.id_associado?.message}
                />
              </div>
              <div>
                <select
                  {...form.register('orgao_codigo')}
                  aria-label="Órgão"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">Selecione o órgão…</option>
                  {(orgaos ?? []).map((o) => (
                    <option key={o.codigo} value={o.codigo}>
                      {o.rotulo}
                    </option>
                  ))}
                </select>
                <ErroCampo
                  mensagem={form.formState.errors.orgao_codigo?.message}
                />
              </div>
              <div>
                <select
                  {...form.register('cargo_codigo')}
                  aria-label="Cargo"
                  className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                >
                  <option value="">Selecione o cargo…</option>
                  {(cargos ?? []).map((o) => (
                    <option key={o.codigo} value={o.codigo}>
                      {o.rotulo}
                    </option>
                  ))}
                </select>
                <ErroCampo
                  mensagem={form.formState.errors.cargo_codigo?.message}
                />
              </div>
              <div>
                <label className="text-sm font-medium">Data de início</label>
                <input
                  type="date"
                  {...form.register('data_inicio')}
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
                <ErroCampo
                  mensagem={form.formState.errors.data_inicio?.message}
                />
              </div>
              <div>
                <label className="text-sm font-medium">
                  Data de fim previsto (opcional)
                </label>
                <input
                  type="date"
                  {...form.register('data_fim_previsto')}
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
                <p className="mt-1 text-xs text-muted-foreground">
                  Em branco, usa a duração padrão do mandato (regra estatutária
                  vigente).
                </p>
              </div>
              <div>
                <label className="text-sm font-medium">
                  Ato de origem (opcional)
                </label>
                <input
                  {...form.register('ato_origem')}
                  placeholder="Ex.: Ata nº 3, deliberação de eleição"
                  className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                />
              </div>
              <div className="sm:col-span-2">
                <Button type="submit" disabled={criar.isPending}>
                  {criar.isPending ? 'Registrando…' : 'Registrar mandato'}
                </Button>
              </div>
            </>
          )}
        </FormShell>
      )}

      {aConfirmar && (
        <ConfirmarQuePassaAdiante
          dados={aConfirmar.dados}
          mandatos={mandatos ?? []}
          associados={associados ?? []}
          onResposta={aConfirmar.responder}
        />
      )}

      {aviso && (
        <p
          role="status"
          className="mb-3 rounded-md border border-amber-600/30 bg-amber-600/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-400"
        >
          {aviso}
        </p>
      )}

      {avisoDaFoto && (
        <p
          role="status"
          className="mb-3 rounded-md border border-amber-600/30 bg-amber-600/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-400"
        >
          A foto desta pessoa no site foi apagada junto com o mandato. Se ela
          voltar a ter mandato, é preciso enviar a foto de novo.
        </p>
      )}

      <div className="v3-space-y-2">
        {(mandatos ?? []).map((m) => (
          <div
            key={m.id_mandato}
            className="rounded-md border border-border p-3 text-sm"
          >
            <div className="flex items-center justify-between">
              <p className="font-medium">
                {nomesPorId.get(m.id_associado) ??
                  `Associado #${m.id_associado}`}
              </p>
              <span
                className={
                  m.vigente
                    ? 'font-medium text-green-700 dark:text-green-400'
                    : 'text-muted-foreground'
                }
              >
                {m.vigente ? 'Vigente' : 'Encerrado'}
              </span>
            </div>
            <p className="text-muted-foreground">
              {rotuloOrgao.get(m.orgao_codigo) ?? m.orgao_codigo} ·{' '}
              {rotuloCargo.get(m.cargo_codigo) ?? m.cargo_codigo}
            </p>
            <p className="text-xs text-muted-foreground">
              {formatarDia(m.data_inicio)} até{' '}
              {/* sem motivo, o fim gravado é só o da posse de quem sucede, no mesmo dia do fim previsto */}
              {m.data_fim_efetivo && m.motivo_encerramento
                ? `${formatarData(m.data_fim_efetivo)} (encerramento antecipado) - ${m.motivo_encerramento}`
                : formatarDia(m.data_fim_previsto)}
            </p>
            {daGovernanca &&
              mandatoDaFoto.get(m.id_associado) === m.id_mandato && (
                <FotoDaDiretoria
                  idAssociado={m.id_associado}
                  nome={
                    nomesPorId.get(m.id_associado) ??
                    `Associado #${m.id_associado}`
                  }
                />
              )}
            {registra && !m.vigente && m.tem_declaracao_de_renuncia && (
              <DeclaracaoDeRenuncia idMandato={m.id_mandato} />
            )}
            {registra && m.vigente && idParaEncerrar !== m.id_mandato && (
              <Button
                variant="outline"
                size="sm"
                className="mt-2"
                onClick={() => setIdParaEncerrar(m.id_mandato)}
              >
                Encerrar mandato
              </Button>
            )}
            {registra && idParaEncerrar === m.id_mandato && (
              <BlocoEncerrarMandato
                mandato={m}
                mandatos={mandatos ?? []}
                associados={associados ?? []}
                onFechar={() => setIdParaEncerrar(null)}
                onEncerrado={(resposta) => {
                  if ('troca_pedida' in resposta) return setAviso(TROCA_PEDIDA)
                  setAviso(
                    resposta.pendencia
                      ? `Vaga aberta: ${resposta.pendencia}`
                      : null,
                  )
                  setAvisoDaFoto(resposta.foto_apagada === true)
                }}
              />
            )}
          </div>
        ))}
        {carregandoMandatos && (
          <p className="text-sm text-muted-foreground">Carregando…</p>
        )}
        {!carregandoMandatos && (mandatos ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhum mandato {apenasVigentes ? 'vigente' : 'registrado'} ainda.
          </p>
        )}
      </div>
    </section>
  )
}

// Alerta de fim de mandato (o servidor já calculava: `/api/mandatos/vencendo`): "descobrir em dezembro que o mandato acabou em abril" é o que o
// calendário e este bloco existem para evitar.
function BlocoMandatosVencendo() {
  const [dias, setDias] = useState(90)
  const { data: vencendo, isLoading } = useQuery({
    queryKey: ['mandatos-vencendo', dias],
    queryFn: () => listarMandatosVencendo(dias),
  })
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
  })
  const { data: cargos } = useQuery({
    queryKey: ['opcoes-catalogo', 'titulo_cargo'],
    queryFn: () => listarOpcoesCatalogo('titulo_cargo'),
  })
  const nomesPorId = new Map(
    (associados ?? []).map((a) => [a.id_associado, a.nome_completo]),
  )
  const rotuloCargo = new Map((cargos ?? []).map((o) => [o.codigo, o.rotulo]))

  return (
    <section className="mb-6 rounded-xl border border-border bg-card p-6">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-semibold">Mandatos vencendo</h2>
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          Nos próximos
          <select
            value={dias}
            onChange={(e) => setDias(Number(e.target.value))}
            aria-label="Janela de vencimento dos mandatos"
            className="h-9 rounded-md border border-input bg-background px-3 text-sm"
          >
            <option value={30}>30 dias</option>
            <option value={60}>60 dias</option>
            <option value={90}>90 dias</option>
            <option value={180}>180 dias</option>
            <option value={365}>365 dias</option>
          </select>
        </label>
      </div>
      <div className="v3-space-y-2">
        {(vencendo ?? []).map((m) => (
          <div
            key={m.id_mandato}
            className="flex items-center justify-between rounded-md border border-border p-3 text-sm"
          >
            <span>
              <span className="font-medium">
                {nomesPorId.get(m.id_associado) ??
                  `Associado #${m.id_associado}`}
              </span>{' '}
              · {rotuloCargo.get(m.cargo_codigo) ?? m.cargo_codigo} · fim em{' '}
              {formatarDia(m.data_fim_previsto)}
            </span>
            <span
              className={
                m.dias_restantes <= 30
                  ? 'font-medium text-destructive'
                  : 'font-medium text-amber-700 dark:text-amber-400'
              }
            >
              {m.dias_restantes === 0
                ? 'Hoje'
                : `Em ${m.dias_restantes} dia(s)`}
            </span>
          </div>
        ))}
        {isLoading && (
          <p className="text-sm text-muted-foreground">Carregando…</p>
        )}
        {!isLoading && (vencendo ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhum mandato vence nos próximos {dias} dias.
          </p>
        )}
      </div>
    </section>
  )
}

function BlocoConflitoInteresse() {
  const [mostrarForm, setMostrarForm] = useState(false)
  const queryClient = useQueryClient()

  const { data: declaracoes, isLoading: carregandoDeclaracoes } = useQuery({
    queryKey: ['conflitos-interesse'],
    queryFn: () => listarConflitosInteresse(),
  })
  const { data: associados } = useQuery({
    queryKey: ['associados'],
    queryFn: listarAssociados,
  })
  const nomesPorId = new Map(
    (associados ?? []).map((a) => [a.id_associado, a.nome_completo]),
  )

  function invalidar() {
    queryClient.invalidateQueries({ queryKey: ['conflitos-interesse'] })
  }

  const declarar = useMutation({
    mutationFn: (v: z.infer<typeof declaracaoConflitoCriarSchema>) =>
      declararConflitoInteresse(v),
    onSuccess: () => {
      invalidar()
      setMostrarForm(false)
    },
  })
  const encerrar = useMutation({
    mutationFn: (idDeclaracao: number) =>
      encerrarConflitoInteresse(idDeclaracao),
    onSuccess: invalidar,
  })

  return (
    <section className="mt-6 rounded-xl border border-border bg-card p-6">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-semibold">Declarações de conflito de interesse</h2>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setMostrarForm((v) => !v)}
        >
          {mostrarForm ? 'Cancelar' : 'Declarar conflito'}
        </Button>
      </div>

      {mostrarForm && (
        <FormShell<z.infer<typeof declaracaoConflitoCriarSchema>>
          schema={declaracaoConflitoCriarSchema}
          defaultValues={{ id_associado: 0, descricao: '' }}
          onSubmit={(v) => declarar.mutateAsync(v)}
          className="mb-4 v3-space-y-2 rounded-md border border-border p-3"
        >
          {(form) => (
            <>
              <select
                {...form.register('id_associado')}
                aria-label="Associado do conflito de interesse"
                className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              >
                <option value="0">Selecione o associado…</option>
                {(associados ?? []).map((a) => (
                  <option key={a.id_associado} value={a.id_associado}>
                    {a.nome_completo}
                  </option>
                ))}
              </select>
              <ErroCampo
                mensagem={form.formState.errors.id_associado?.message}
              />
              <input
                {...form.register('descricao')}
                aria-label="Descrição do conflito de interesse"
                placeholder="Descreva o conflito de interesse"
                className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              />
              <ErroCampo mensagem={form.formState.errors.descricao?.message} />
              <Button type="submit" size="sm" disabled={declarar.isPending}>
                {declarar.isPending ? 'Declarando…' : 'Declarar'}
              </Button>
            </>
          )}
        </FormShell>
      )}

      {encerrar.isError && (
        <p role="alert" className="mb-2 text-sm text-destructive">
          {(encerrar.error as Error).message}
        </p>
      )}

      <div className="v3-space-y-2">
        {(declaracoes ?? []).map((d) => (
          <div
            key={d.id_declaracao}
            className="rounded-md border border-border p-3 text-sm"
          >
            <div className="flex items-center justify-between">
              <p className="font-medium">
                {nomesPorId.get(d.id_associado) ??
                  `Associado #${d.id_associado}`}
              </p>
              {d.ativa && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={encerrar.isPending}
                  onClick={() => encerrar.mutate(d.id_declaracao)}
                >
                  Encerrar
                </Button>
              )}
            </div>
            <p className="text-muted-foreground">{d.descricao}</p>
            <p className="text-xs text-muted-foreground">
              Declarado em {formatarData(d.criado_em, { comHora: true })}
            </p>
          </div>
        ))}
        {carregandoDeclaracoes && (
          <p className="text-sm text-muted-foreground">Carregando…</p>
        )}
        {!carregandoDeclaracoes && (declaracoes ?? []).length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nenhuma declaração ativa.
          </p>
        )}
      </div>
    </section>
  )
}

export function MandatosPage() {
  const { data: eu } = useMe()
  const daGovernanca = !!eu?.permissoes.includes('governanca')
  return (
    <>
      <PageHeader
        titulo="Mandatos e órgãos"
        descricao="Posse, encerramento e conflito de interesse (Art. 20/26)."
        trilha={[
          { rotulo: 'Governança', href: '/governanca' },
          { rotulo: 'Mandatos' },
        ]}
      />
      {/* v9.6t: o 2º Secretário no lugar do 1º registra mandatos sem ter o resto da Governança */}
      <TrocaDoPresidente className="mb-6" />
      {daGovernanca && <BlocoMandatosVencendo />}
      <BlocoMandatos daGovernanca={daGovernanca} />
      {daGovernanca && <BlocoConflitoInteresse />}
    </>
  )
}
