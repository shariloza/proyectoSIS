import { useMutation } from "@tanstack/react-query";

import { api } from "../../api/client";
import { ErrorAlert } from "../../components/Status";

/**
 * Pregunta opcional después de la estimación: el resultado real.
 * Se guarda junto al resultado de la IA; entra al re-entrenamiento solo cuando un administrador lo confirma.
 */
export function ActualResultForm({ predictionId }: { predictionId: string }) {
  const save = useMutation({ mutationFn: (actual: 0 | 1) => api.recordActualResult(predictionId, actual) });

  if (save.isSuccess) {
    return (
      <section className="card alert-success" role="status">
        Gracias. Guardamos el resultado real junto a la estimación. Cuando un administrador lo confirme,
        servirá para mejorar el modelo.
      </section>
    );
  }

  return (
    <section className="card stack" aria-labelledby="resultado-real">
      <h2 id="resultado-real">¿Conoces el resultado real? (opcional)</h2>
      <p className="small muted" style={{ margin: 0 }}>
        Si un profesional ya evaluó tu caso, puedes indicarlo. Se guarda junto al resultado de la IA, sin
        datos que te identifiquen, y solo se puede responder una vez.
      </p>
      <div className="actual-buttons">
        <button
          type="button"
          className="button button-secondary"
          disabled={save.isPending}
          onClick={() => save.mutate(1)}
        >
          Sí, tengo depresión
        </button>
        <button
          type="button"
          className="button button-secondary"
          disabled={save.isPending}
          onClick={() => save.mutate(0)}
        >
          No tengo depresión
        </button>
      </div>
      <ErrorAlert error={save.error} />
    </section>
  );
}
