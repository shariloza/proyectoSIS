import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api, type DatasetUpload } from "../../api/client";
import { ErrorAlert, Loading } from "../../components/Status";
import { dateTime } from "../../lib/format";

const MAX_MB = 10;

// Columnas que debe traer el CSV (las mismas del dataset original de Kaggle).
const TEMPLATE_COLUMNS = [
  "Gender",
  "Age",
  "Academic Pressure",
  "CGPA",
  "Study Satisfaction",
  "Sleep Duration",
  "Dietary Habits",
  "Degree",
  "Work/Study Hours",
  "Financial Stress",
  "Family History of Mental Illness",
  "Depression",
];
const TEMPLATE_EXAMPLE = [
  "Female",
  "21",
  "4",
  "7.5",
  "2",
  "5-6 hours",
  "Moderate",
  "BSc",
  "9",
  "4",
  "No",
  "1",
];

function downloadTemplate() {
  const content = `${TEMPLATE_COLUMNS.join(",")}\n${TEMPLATE_EXAMPLE.join(",")}\n`;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([content], { type: "text/csv" }));
  link.download = "plantilla-entrenamiento.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}

export function DatasetsPage() {
  const queryClient = useQueryClient();
  const uploads = useQuery({ queryKey: ["uploads"], queryFn: api.uploads });
  const summary = useQuery({ queryKey: ["training-data"], queryFn: api.trainingDataSummary });
  const [file, setFile] = useState<File | null>(null);
  const [clientError, setClientError] = useState<string | null>(null);
  const upload = useMutation({
    mutationFn: api.uploadDataset,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["uploads"] });
      void queryClient.invalidateQueries({ queryKey: ["training-data"] });
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!file) return;
    // Validación rápida para la UX; la revisión fila por fila la hace la API.
    if (!file.name.toLowerCase().endsWith(".csv")) return setClientError("El archivo debe ser .csv.");
    if (file.size > MAX_MB * 1024 * 1024) return setClientError(`El archivo supera ${MAX_MB} MB.`);
    setClientError(null);
    upload.mutate(file);
  };

  return (
    <div className="stack">
      <header className="page-header">
        <h1>Datos de entrenamiento</h1>
        <p>
          Carga un CSV con las columnas del dataset original. El sistema revisa <strong>fila por fila</strong>
          : las filas nuevas se guardan en la base de datos, y las inválidas o duplicadas se cuentan pero no
          se guardan. El archivo en sí no se guarda.
        </p>
      </header>

      {summary.data && (
        <section className="card grid grid-3" aria-label="Datos en la base">
          <div className="stat">
            <span className="stat-label">Filas cargadas por CSV</span>
            <span className="stat-value">{summary.data.uploaded_rows.toLocaleString("es")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Resultados reales confirmados</span>
            <span className="stat-value">{summary.data.labeled_predictions.toLocaleString("es")}</span>
            {summary.data.pending_confirmation > 0 && (
              <span className="small muted">
                + {summary.data.pending_confirmation.toLocaleString("es")} sin confirmar (no entrenan;
                revísalos en el Historial)
              </span>
            )}
          </div>
          <div className="stat">
            <span className="stat-label">Total para entrenar</span>
            <span className="stat-value">{summary.data.available_rows.toLocaleString("es")}</span>
          </div>
        </section>
      )}

      <form className="card stack" onSubmit={submit}>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2>Cargar un CSV</h2>
          <button type="button" className="button button-secondary" onClick={downloadTemplate}>
            ⬇ Descargar plantilla
          </button>
        </div>
        <div className="field">
          <label htmlFor="file">Archivo CSV (máx. {MAX_MB} MB)</label>
          <input
            id="file"
            type="file"
            accept=".csv,text/csv"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              upload.reset();
            }}
          />
        </div>
        {clientError && (
          <div className="alert alert-error" role="alert">
            {clientError}
          </div>
        )}
        <ErrorAlert error={upload.error} />
        {upload.data && <UploadResult result={upload.data} />}
        <button className="button button-primary" type="submit" disabled={!file || upload.isPending}>
          {upload.isPending ? "Revisando fila por fila…" : "Cargar y revisar"}
        </button>
      </form>

      <section className="card stack">
        <h2>Historial de cargas</h2>
        {uploads.isPending && <Loading />}
        <ErrorAlert error={uploads.error} />
        {uploads.data?.length === 0 && (
          <p className="muted">Todavía no se cargó ningún archivo. La base de datos está vacía.</p>
        )}
        {uploads.data && uploads.data.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Fecha</th>
                  <th>Archivo</th>
                  <th className="numeric">Enviadas</th>
                  <th className="numeric">Cargadas</th>
                  <th className="numeric">Duplicadas</th>
                  <th className="numeric">Inválidas</th>
                </tr>
              </thead>
              <tbody>
                {uploads.data.map((item) => (
                  <tr key={item.id}>
                    <td>{dateTime(item.created_at)}</td>
                    <td>{item.original_filename}</td>
                    <td className="numeric">{item.rows_received.toLocaleString("es")}</td>
                    <td className="numeric check-ok">{item.rows_loaded.toLocaleString("es")}</td>
                    <td className="numeric">{item.rows_duplicated.toLocaleString("es")}</td>
                    <td className="numeric">{item.rows_invalid.toLocaleString("es")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function UploadResult({ result }: { result: DatasetUpload }) {
  return (
    <div className="alert alert-success stack" role="status">
      <strong>{result.message}</strong>
      <div className="counters">
        <span className="counter counter-loaded">
          <b>{result.rows_loaded.toLocaleString("es")}</b> cargadas
        </span>
        <span className="counter counter-duplicated">
          <b>{result.rows_duplicated.toLocaleString("es")}</b> duplicadas
        </span>
        <span className="counter counter-invalid">
          <b>{result.rows_invalid.toLocaleString("es")}</b> inválidas
        </span>
      </div>
      {result.ignored_columns.length > 0 && (
        <p className="small" style={{ margin: 0 }}>
          Columnas ignoradas y no guardadas: {result.ignored_columns.join(", ")}.
        </p>
      )}
      {result.invalid_rows.length > 0 && (
        <details>
          <summary>Ver por qué se rechazaron las filas inválidas</summary>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th className="numeric">Línea</th>
                  <th>Motivo</th>
                </tr>
              </thead>
              <tbody>
                {result.invalid_rows.map((row) => (
                  <tr key={row.line}>
                    <td className="numeric">{row.line}</td>
                    <td>{row.reasons.join(" · ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {result.rows_invalid > result.invalid_rows.length && (
            <p className="small muted">Se muestran las primeras {result.invalid_rows.length}.</p>
          )}
        </details>
      )}
      {result.rows_loaded > 0 && <Link to="/admin/modelos">Entrenar con los datos nuevos →</Link>}
    </div>
  );
}
