import { expect, test, type Page } from "@playwright/test";

import { capture, datasetSample, fullDataset, loginAsAdmin } from "./support";

// Entrenar con el dataset completo y los 4 algoritmos toma algunos minutos.
const TRAINING_TIMEOUT = 10 * 60_000;
// Revisar y guardar las 27 901 filas del dataset completo toma unos 20 segundos.
const UPLOAD_TIMEOUT = 90_000;

async function upload(page: Page, name: string, content: Buffer) {
  await page.goto("/admin/datasets");
  await page.getByLabel(/Archivo CSV/).setInputFiles({ name, mimeType: "text/csv", buffer: content });
  await page.getByRole("button", { name: "Cargar y revisar" }).click();
}

async function activeVersion(page: Page): Promise<string | null> {
  const response = await page.request.get("/api/v1/models/active");
  return response.ok() ? ((await response.json()).version as string) : null;
}

// Este archivo corre primero (orden alfabético, un solo worker): deja un modelo activo para el resto.
test.describe.serial("administración", () => {
  test.beforeEach(async ({ page }) => loginAsAdmin(page));

  test("el primer CSV se revisa fila por fila y entrena el modelo que el admin activa", async ({ page }) => {
    test.setTimeout(TRAINING_TIMEOUT + 2 * 60_000);

    await upload(page, "student_depression_dataset.csv", fullDataset());
    const result = page.getByRole("main").getByRole("status").filter({ hasText: "Se enviaron" });
    await expect(result).toContainText(
      /Se enviaron 27901 filas para carga: se cargaron \d+ filas exitosamente, \d+ filas no fueron cargadas por duplicidad y 44 eran inválidas\./,
      { timeout: UPLOAD_TIMEOUT },
    );
    await capture(page, "05-carga-fila-por-fila");

    await page.getByRole("navigation").getByRole("link", { name: "Entrenamiento" }).click();
    const enqueued = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/v1/training-jobs") && response.request().method() === "POST",
    );
    await page
      .getByRole("button", { name: /^(Entrenar el primer modelo|Re-entrenar)$/ })
      .first()
      .click();
    expect((await enqueued).status()).toBe(202);
    await expect(page.getByText(/En cola|Entrenando/).first()).toBeVisible();
    await capture(page, "06-entrenamiento-en-curso");

    await expect(page.getByText("Terminado").first()).toBeVisible({ timeout: TRAINING_TIMEOUT });
    const heading = page.getByRole("heading", { name: /^3\. Candidato v\d+/ });
    await expect(heading).toBeVisible();
    await capture(page, "07-candidato");

    const candidate = (await heading.textContent())?.match(/Candidato (v\d+)/)?.[1] ?? "";
    const activateButton = page.getByRole("button", { name: `Activar ${candidate}` });
    await expect(activateButton).toBeEnabled();
    page.once("dialog", (dialog) => dialog.accept());
    await activateButton.click();
    await expect(page.getByText(`El modelo ${candidate} está activo.`)).toBeVisible();
    expect(await activeVersion(page)).toBe(candidate);
  });

  test("volver a cargar el mismo archivo no duplica ninguna fila", async ({ page }) => {
    test.setTimeout(2 * UPLOAD_TIMEOUT);
    await upload(page, "otra-vez.csv", fullDataset());

    await expect(page.getByRole("main").getByRole("status").filter({ hasText: "Se enviaron" })).toContainText(
      "se cargaron 0 filas exitosamente, 27857 filas no fueron cargadas por duplicidad y 44 eran inválidas.",
      { timeout: UPLOAD_TIMEOUT },
    );
    await expect(page.getByRole("row").nth(1)).toContainText("otra-vez.csv");
    await capture(page, "08-carga-duplicada");
  });

  test("un archivo con columnas faltantes se rechaza explicando el problema", async ({ page }) => {
    const withoutCgpa = datasetSample(600, (line) => line.split(",").slice(0, 7).join(","));

    await upload(page, "incompleto.csv", withoutCgpa);

    await expect(page.getByRole("alert")).toContainText("El archivo no se puede cargar.");
    await expect(page.getByRole("alert")).toContainText("faltan columnas");
  });

  test("cada predicción guarda el resultado de la IA y el resultado real", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Estimar mi nivel de riesgo" }).click();
    const version = await page.getByText(/Probabilidad estimada por el modelo/).textContent();
    await page.getByRole("button", { name: "Sí, tengo depresión" }).click();
    await expect(page.getByText("Guardamos el resultado real")).toBeVisible();

    await page.goto("/admin/historial");
    const firstRow = page.getByRole("row").nth(1);
    await expect(firstRow).toContainText("Edad: 21");
    await expect(firstRow).toContainText(version?.split(" ").at(-1) ?? "v");
    await expect(firstRow.getByRole("button", { name: "Con depresión" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(firstRow).toContainText(/La IA (acertó|falló)/);
    // Lo que reporta el estudiante no entrena hasta que el administrador lo confirma.
    await expect(firstRow).toContainText("sin confirmar");
    await capture(page, "04-historial");
    await firstRow.getByRole("button", { name: "Confirmar" }).click();
    await expect(firstRow).not.toContainText("sin confirmar");

    // El administrador puede corregir el resultado real.
    await firstRow.getByRole("button", { name: "Sin depresión" }).click();
    await expect(firstRow.getByRole("button", { name: "Sin depresión" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });
});
