import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, type PredictionHistoryItem } from "../../api/client";
import { ErrorAlert, Loading } from "../../components/Status";
import { dateTime, percent, RISK_LABEL } from "../../lib/format";

const PAGE_SIZE = 15;

const INPUT_LABELS: Record<string, string> = {
  age: "Edad",
  gender: "Género",
  grade_point_average: "Promedio",
  academic_pressure: "Presión académica",
  study_satisfaction: "Satisfacción",
  work_study_hours: "Horas estudio",
  financial_stress: "Estrés financiero",
  sleep_duration: "Sueño",
  dietary_habits: "Alimentación",
  education_level: "Estudios",
  family_history: "Antecedentes",
};

export function HistoryPage() {
  const [page, setPage] = useState(1);
  const history = useQuery({
    queryKey: ["predictions", page],
    queryFn: () => api.history(page, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const totalPages = history.data ? Math.max(1, Math.ceil(history.data.total / PAGE_SIZE)) : 1;

  return (
    <div className="stack">
      <header className="page-header">
        <h1>Historial de predicciones</h1>
        <p>
          Cada predicción guarda los datos enviados, el <strong>resultado de la IA</strong>, el{" "}
          <strong>resultado real</strong> (lo ingresa una persona) y la versión del modelo. Lo que reporta el
          estudiante queda <strong>sin confirmar</strong> y no entrena; al registrarlo o confirmarlo aquí, se
          suma a los datos de entrenamiento. Información sensible: acceso solo para administración.
        </p>
        <div className="disclaimer" role="note">
          <strong>Importante: </strong>
          Cada resultado de la IA es una estimación estadística con fines académicos y NO es un diagnóstico.
          Si un estudiante siente malestar emocional, debe buscar apoyo de un profesional de la salud mental o
          de los servicios de bienestar de su universidad.
        </div>
      </header>
      <section className="card">
        {history.isPending && <Loading />}
        <ErrorAlert error={history.error} />
        {history.data && history.data.items.length === 0 && (
          <p className="muted">Todavía no hay predicciones.</p>
        )}
        {history.data && history.data.items.length > 0 && (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Fecha</th>
                    <th>Datos enviados</th>
                    <th>Resultado IA</th>
                    <th className="numeric">Probabilidad</th>
                    <th>Resultado real</th>
                    <th>Modelo</th>
                  </tr>
                </thead>
                <tbody>
                  {history.data.items.map((item) => (
                    <tr key={item.id}>
                      <td>{dateTime(item.created_at)}</td>
                      <td className="small">
                        {Object.entries(item.input)
                          .map(([key, value]) => `${INPUT_LABELS[key] ?? key}: ${String(value)}`)
                          .join(" · ")}
                      </td>
                      <td>
                        <span className={`badge badge-${item.risk_band}`}>{RISK_LABEL[item.risk_band]}</span>
                      </td>
                      <td className="numeric">{percent(item.probability)}</td>
                      <td>
                        <ActualResult item={item} />
                      </td>
                      <td>{item.model_version}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pager">
              <span className="muted small">
                {history.data.total} predicciones · página {page} de {totalPages}
              </span>
              <div className="row">
                <button
                  className="button button-secondary"
                  disabled={page <= 1}
                  onClick={() => setPage((current) => current - 1)}
                >
                  ← Anterior
                </button>
                <button
                  className="button button-secondary"
                  disabled={page >= totalPages}
                  onClick={() => setPage((current) => current + 1)}
                >
                  Siguiente →
                </button>
              </div>
            </div>
          </>
        )}
      </section>
    </div>
  );
}

const ACTUAL_LABEL = { 1: "Con depresión", 0: "Sin depresión" } as const;

/** Resultado real de una predicción. El administrador puede registrarlo o corregirlo aquí. */
function ActualResult({ item }: { item: PredictionHistoryItem }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (actual: 0 | 1) => api.recordActualResult(item.id, actual),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["predictions"] }),
  });
  const actual = item.actual_class === 0 || item.actual_class === 1 ? item.actual_class : null;
  const matches = actual === null ? null : actual === item.prediction;
  const pending = actual !== null && !item.actual_confirmed;

  return (
    <div className="stack" style={{ gap: "0.25rem" }}>
      {matches !== null && (
        <span className={`small check ${matches ? "check-ok" : "check-fail"}`}>
          {matches ? "✓ La IA acertó" : "✗ La IA falló"}
        </span>
      )}
      {pending && (
        <div className="row" style={{ gap: "0.5rem", alignItems: "center" }}>
          <span className="small muted">Reportado por el estudiante · sin confirmar (no entrena)</span>
          <button
            type="button"
            className="button button-secondary"
            disabled={save.isPending}
            onClick={() => save.mutate(actual)}
          >
            Confirmar
          </button>
        </div>
      )}
      <div className="actual-buttons" role="group" aria-label="Resultado real">
        {([1, 0] as const).map((value) => (
          <button
            key={value}
            type="button"
            className={`button ${item.actual_class === value ? "button-primary" : "button-secondary"}`}
            aria-pressed={item.actual_class === value}
            disabled={save.isPending}
            onClick={() => save.mutate(value)}
          >
            {ACTUAL_LABEL[value]}
          </button>
        ))}
      </div>
      {save.isError && <span className="small check-fail">No se pudo guardar.</span>}
    </div>
  );
}
