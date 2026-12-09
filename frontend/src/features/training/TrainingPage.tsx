import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";

import {
  api,
  ApiError,
  type ModelDetail,
  type TrainingDataSummary,
  type TrainingJob,
} from "../../api/client";
import { ErrorAlert, Loading, StatusBadge } from "../../components/Status";
import { dateTime, decimal } from "../../lib/format";
import { AcceptanceTable } from "../metrics/MetricsPage";
import { testMetrics } from "../metrics/evaluation";

const POLL_MS = 3000;
const IN_PROGRESS = new Set(["PENDING", "RUNNING"]);
const ACTIVATABLE = new Set(["APPROVED", "RETIRED"]);

/** Modelo activo, o null si todavía no hay ninguno (sistema recién instalado). */
async function activeModelOrNull(): Promise<ModelDetail | null> {
  try {
    return await api.activeModel();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function TrainingPage() {
  const queryClient = useQueryClient();
  const refreshModels = () => {
    void queryClient.invalidateQueries({ queryKey: ["models"] });
    void queryClient.invalidateQueries({ queryKey: ["training-data"] });
  };

  const summary = useQuery({ queryKey: ["training-data"], queryFn: api.trainingDataSummary });
  const jobs = useQuery({
    queryKey: ["training-jobs"],
    queryFn: api.trainingJobs,
    // Mientras haya un trabajo en curso se consulta su estado periódicamente.
    refetchInterval: (query) =>
      query.state.data?.some((job) => IN_PROGRESS.has(job.status)) ? POLL_MS : false,
  });
  const enqueue = useMutation({
    mutationFn: api.enqueueTraining,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["training-jobs"] }),
  });

  const latest = jobs.data?.[0];
  const isFirstModel = summary.data?.last_model_version === null;
  const enoughRows = summary.data ? summary.data.available_rows >= summary.data.minimum_rows : false;
  const busy = latest !== undefined && IN_PROGRESS.has(latest.status);
  const actionLabel = isFirstModel ? "Entrenar el primer modelo" : "Re-entrenar";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    enqueue.mutate();
  };

  return (
    <div className="stack">
      <header className="page-header">
        <h1>Entrenamiento del modelo</h1>
        <p>
          El modelo se entrena con <strong>todos los datos de la base</strong>: las filas cargadas por CSV y
          las predicciones a las que alguien les registró el resultado real. El entrenamiento corre en segundo
          plano y el modelo resultante nunca se activa solo: tú decides si lo activas. Siempre puedes volver a
          la versión anterior.
        </p>
      </header>

      <form className="card stack" onSubmit={submit}>
        <h2>1. {actionLabel}</h2>
        {summary.isPending && <Loading />}
        <ErrorAlert error={summary.error} />
        {summary.data && <DataToUse summary={summary.data} enoughRows={enoughRows} />}
        <ErrorAlert error={enqueue.error} />
        <button
          className="button button-primary"
          type="submit"
          disabled={enqueue.isPending || !enoughRows || busy}
        >
          {enqueue.isPending ? "Enviando…" : actionLabel}
        </button>
      </form>

      <section className="card stack" aria-live="polite">
        <h2>2. Estado del último trabajo</h2>
        {jobs.isPending && <Loading />}
        <ErrorAlert error={jobs.error} />
        {jobs.data && !latest && <p className="muted">Aún no se ha solicitado ningún entrenamiento.</p>}
        {latest && <JobStatus job={latest} />}
      </section>

      {latest?.result_model && (
        <CandidateReview candidateId={latest.result_model.id} onChanged={refreshModels} />
      )}

      <Versions onChanged={refreshModels} />
    </div>
  );
}

function DataToUse({ summary, enoughRows }: { summary: TrainingDataSummary; enoughRows: boolean }) {
  if (!enoughRows) {
    return (
      <div className="alert alert-warning" role="status">
        Hay {summary.available_rows.toLocaleString("es")} filas en la base y se necesitan al menos{" "}
        {summary.minimum_rows.toLocaleString("es")} para entrenar.{" "}
        <Link to="/admin/datasets">Cargar un CSV →</Link>
      </div>
    );
  }
  return (
    <div className="alert alert-info stack" role="status">
      <span>
        Se entrenará con <strong>{summary.available_rows.toLocaleString("es")} filas</strong>:{" "}
        {summary.uploaded_rows.toLocaleString("es")} de cargas CSV y{" "}
        {summary.labeled_predictions.toLocaleString("es")} predicciones con resultado real confirmado por un
        administrador.
      </span>
      {summary.last_model_version ? (
        <span className="small">
          Hay {summary.new_rows_since_last_model.toLocaleString("es")} filas nuevas desde el último modelo (
          {summary.last_model_version}, entrenado con {summary.last_model_rows?.toLocaleString("es")} filas).
        </span>
      ) : (
        <span className="small">Todavía no hay modelos: este será el v1.</span>
      )}
    </div>
  );
}

function JobStatus({ job }: { job: TrainingJob }) {
  return (
    <div className="stack">
      <div className="row">
        <StatusBadge status={job.status} />
        {IN_PROGRESS.has(job.status) && <Loading label="El worker está entrenando y evaluando modelos…" />}
      </div>
      <dl className="grid grid-3 small" style={{ margin: 0 }}>
        <div>
          <dt className="muted">Solicitado</dt>
          <dd>{dateTime(job.created_at)}</dd>
        </div>
        <div>
          <dt className="muted">Inicio</dt>
          <dd>{dateTime(job.started_at)}</dd>
        </div>
        <div>
          <dt className="muted">Fin</dt>
          <dd>{dateTime(job.finished_at)}</dd>
        </div>
      </dl>
      {job.error_message && (
        <div className="alert alert-error" role="alert">
          {job.error_message}
        </div>
      )}
    </div>
  );
}

function CandidateReview({ candidateId, onChanged }: { candidateId: string; onChanged: () => void }) {
  const candidate = useQuery({ queryKey: ["models", candidateId], queryFn: () => api.model(candidateId) });
  const active = useQuery({ queryKey: ["models", "active"], queryFn: activeModelOrNull });
  const activate = useMutation({ mutationFn: api.activate, onSuccess: onChanged });

  if (candidate.isPending || active.isPending) return <Loading />;
  if (candidate.error || active.error) return <ErrorAlert error={candidate.error ?? active.error} />;

  const current = active.data;
  const isActive = candidate.data.id === current?.id;
  const confirmation = current
    ? `¿Activar el modelo ${candidate.data.version}? El modelo actual quedará retirado.`
    : `¿Activar el modelo ${candidate.data.version}? Las predicciones empezarán a usarlo.`;

  return (
    <section className="card stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>
          3. Candidato {candidate.data.version}
          {current && !isActive ? ` frente al activo ${current.version}` : ""}
        </h2>
        <StatusBadge status={candidate.data.status} />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        Entrenado con {candidate.data.training_row_count.toLocaleString("es")} filas.
      </p>
      {current && !isActive && <ComparisonTable active={current} candidate={candidate.data} />}
      {!current && (
        <p className="small">
          Todavía no hay un modelo activo. Revisa los criterios y, si te convence, actívalo para empezar a
          predecir.
        </p>
      )}
      <details>
        <summary>Criterios de aceptación del candidato</summary>
        <AcceptanceTable model={candidate.data} />
      </details>
      <ErrorAlert error={activate.error} />
      {activate.isSuccess && (
        <div className="alert alert-success" role="status">
          El modelo {activate.data.version} está activo. Las nuevas predicciones lo usarán.
        </div>
      )}
      {!isActive && (
        <button
          className="button button-primary"
          disabled={!ACTIVATABLE.has(candidate.data.status) || activate.isPending}
          onClick={() => window.confirm(confirmation) && activate.mutate(candidate.data.id)}
        >
          Activar {candidate.data.version}
        </button>
      )}
      {candidate.data.status === "REJECTED" && (
        <p className="small muted">
          Este candidato no cumplió los criterios de aceptación y no puede activarse.
        </p>
      )}
    </section>
  );
}

function ComparisonTable({ active, candidate }: { active: ModelDetail; candidate: ModelDetail }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Métrica (test)</th>
            <th className="numeric">Activo {active.version}</th>
            <th className="numeric">Candidato {candidate.version}</th>
            <th className="numeric">Diferencia</th>
          </tr>
        </thead>
        <tbody>
          {comparisonRows(active, candidate).map((row) => (
            <tr key={row.label}>
              <td>{row.label}</td>
              <td className="numeric">{decimal(row.active)}</td>
              <td className="numeric">{decimal(row.candidate)}</td>
              <td className={`numeric check ${row.candidate >= row.active ? "check-ok" : "check-fail"}`}>
                {row.candidate >= row.active ? "+" : ""}
                {decimal(row.candidate - row.active)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function comparisonRows(active: ModelDetail, candidate: ModelDetail) {
  const activeMetrics = testMetrics(active);
  const candidateMetrics = testMetrics(candidate);
  return [
    { label: "ROC-AUC", active: activeMetrics.roc_auc, candidate: candidateMetrics.roc_auc },
    { label: "F1 macro", active: activeMetrics.f1_macro, candidate: candidateMetrics.f1_macro },
    {
      label: "Recall (con depresión)",
      active: activeMetrics.per_class["1"].recall,
      candidate: candidateMetrics.per_class["1"].recall,
    },
    {
      label: "Precisión (con depresión)",
      active: activeMetrics.per_class["1"].precision,
      candidate: candidateMetrics.per_class["1"].precision,
    },
  ];
}

function Versions({ onChanged }: { onChanged: () => void }) {
  const models = useQuery({ queryKey: ["models"], queryFn: api.models });
  const activate = useMutation({ mutationFn: api.activate, onSuccess: onChanged });
  const rollback = useMutation({ mutationFn: api.rollback, onSuccess: onChanged });

  return (
    <section className="card stack">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>Versiones y rollback</h2>
        <button
          className="button button-secondary"
          disabled={rollback.isPending}
          onClick={() => window.confirm("¿Volver a la versión activa anterior?") && rollback.mutate()}
        >
          ↩ Volver a la versión anterior
        </button>
      </div>
      <ErrorAlert error={activate.error ?? rollback.error} />
      {rollback.isSuccess && (
        <div className="alert alert-success" role="status">
          Rollback realizado: {rollback.data.version} vuelve a estar activo.
        </div>
      )}
      {models.isPending && <Loading />}
      <ErrorAlert error={models.error} />
      {models.data?.length === 0 && <p className="muted">Todavía no hay modelos entrenados.</p>}
      {models.data && models.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Versión</th>
                <th>Estado</th>
                <th className="numeric">ROC-AUC</th>
                <th className="numeric">Filas</th>
                <th>Entrenado</th>
                <th>Acción</th>
              </tr>
            </thead>
            <tbody>
              {models.data.map((modelVersion) => (
                <tr key={modelVersion.id}>
                  <td>
                    {modelVersion.version} <span className="small muted">{modelVersion.algorithm}</span>
                  </td>
                  <td>
                    <StatusBadge status={modelVersion.status} />
                  </td>
                  <td className="numeric">{decimal(modelVersion.roc_auc)}</td>
                  <td className="numeric">{modelVersion.training_row_count.toLocaleString("es")}</td>
                  <td>{dateTime(modelVersion.trained_at)}</td>
                  <td>
                    {ACTIVATABLE.has(modelVersion.status) && (
                      <button
                        className="button button-secondary"
                        disabled={activate.isPending}
                        onClick={() =>
                          window.confirm(`¿Activar ${modelVersion.version}?`) &&
                          activate.mutate(modelVersion.id)
                        }
                      >
                        Activar
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
