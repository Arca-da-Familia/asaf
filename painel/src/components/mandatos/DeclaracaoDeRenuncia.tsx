import { useMutation } from '@tanstack/react-query'

import { Button } from '@/components/ui/button'
import { lerDeclaracaoDeRenuncia } from '@/lib/api'

// O texto de quem renunciou é dado pessoal: só vem quando a pessoa pede para ler, e o servidor anota quem leu.
export function DeclaracaoDeRenuncia({ idMandato }: { idMandato: number }) {
  const ler = useMutation({
    mutationFn: () => lerDeclaracaoDeRenuncia(idMandato),
  })
  if (ler.data)
    return (
      <blockquote className="mt-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm break-words whitespace-pre-wrap">
        {ler.data.declaracao}
      </blockquote>
    )
  return (
    <div className="mt-2">
      <Button
        variant="outline"
        size="sm"
        disabled={ler.isPending}
        onClick={() => ler.mutate()}
      >
        {ler.isPending ? 'Abrindo…' : 'Ler a declaração de renúncia'}
      </Button>
      {ler.error && (
        <p role="alert" className="mt-1 text-sm text-destructive">
          {ler.error.message}
        </p>
      )}
    </div>
  )
}
