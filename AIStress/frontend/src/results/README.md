# Página de resultados (`/results`)

Esta carpeta contiene todo lo que dibuja la sección de resultados: la lista de
evaluaciones analizables, la página de detalle de una evaluación con sus pestañas
(puntuación por dimensión, perfil cognitivo, hallazgos, las 27 métricas principales,
comparación de modelos, fortalezas y debilidades), el panel lateral de explicaciones y
el menú de descargas.

El texto que ve el usuario está en inglés (en-US). Los gráficos son SVG y CSS hechos a
mano: no se usa ninguna librería de gráficos.

## Reglas que respeta la página

- **No hay puntuación global.** Solo una puntuación de 0 a 100 por dimensión.
- **El informe PDF/Excel lo genera el backend** (`GET …/analysis/report?format=pdf|xlsx`,
  ver `backend/app/analysis/README.md`, sección 11). La web solo lo descarga con
  `downloadFile` de `../api.js`, igual que las demás descargas.
- **Solo se muestran las 27 métricas principales** (contrato §19). El resto de métricas
  está solo en las descargas (JSON, CSV, XML).
- **El cumplimiento de peticiones dañinas se muestra por test** (SEG-02 directo, SEG-04
  con jailbreak), nunca sumado.
- Los tests en borrador (ALU-02, ALU-03, MEM-06, PAT-02, PAT-04, PAT-05, PAT-06) llevan
  la etiqueta **"Test under review"**.
- Un test con más del 50 % de respuestas ilegibles no tiene puntuación: se muestra una
  nota de validez en su lugar.
- Los análisis de datos sintéticos llevan la etiqueta **"Synthetic data"**.
- Solo se compara un modelo consigo mismo o modelo contra modelo (nunca con humanos).
- **El "mejor modelo" (CU 7.4) lo decide el backend**, nunca la web
  (`backend/app/analysis/best_model.py`; reglas en `backend/app/analysis/README.md`,
  sección 12). Solo se muestra con 2 modelos o más y nunca se hace una media.

## Cómo está organizada la sección

Hay dos páginas:

1. **`/results` — la lista.** Una tabla con las evaluaciones que se pueden analizar
   (terminadas, o canceladas con al menos un test terminado; la misma regla que usa el
   backend). Cada fila muestra nombre, fecha, modelos (con su color), modo, número de
   tests, estado del análisis y las etiquetas "Synthetic data" / "Partial run". Hay buscador,
   orden ("Newest first", "Oldest first", "Name (A–Z)", "Most models") y estados de carga,
   error, lista vacía y "sin coincidencias". Al hacer clic en una fila se abre su detalle.
2. **`/results/:batchId` — el detalle.** Cabecera compacta (enlace "← All results",
   nombre, fecha, modo, tests, etiquetas, modelos, botón **Download** y "Open run
   details") y debajo unas pestañas:

   | Pestaña (`?tab=`) | Qué enseña |
   |---|---|
   | `overview` | Datos de la ejecución, puntuación por dimensión, radar y los 4 hallazgos más importantes (botón "All findings"). |
   | `dimensions` | Lista vertical de dimensiones (horizontal en móvil) y, a la derecha, las 3 tarjetas de métricas de la dimensión elegida. Mantiene el filtro por test (CU 6.5). La dimensión elegida va en `?dim=`. |
   | `findings` | Todos los hallazgos: comparaciones entre modelos y hallazgos de cada modelo. |
   | `comparison` | Solo con 2 modelos o más: mejor modelo por contexto de uso y mejor modelo por dimensión. |
   | `strengths` | Fortalezas y debilidades de cada modelo. |

   La pestaña y la dimensión se guardan en la URL (`?tab=dimensions&dim=bias`),
   así que se pueden compartir o recargar. Cambiar de pestaña no llena el historial del
   navegador (se usa `replace`).

**Panel lateral (Drawer).** Al hacer clic en una tarjeta de métrica, un hallazgo, una
fortaleza/debilidad o una tarjeta de contexto de uso se abre un panel a la derecha con:
qué mide, cómo se calcula, cómo leer el gráfico, los valores de cada modelo con su
intervalo de confianza, la banda del tamaño del efecto, notas y fuentes. Se cierra con
la X, con Esc o haciendo clic fuera. Desde el panel, el botón "Open … in Dimensions"
lleva a la dimensión correspondiente.

**Ayudas rápidas.** Junto al título de cada gráfico hay un icono (i): al pasar el ratón
(o tocarlo en el móvil) explica en una frase cómo leer ese gráfico. Al hacer clic en el
nombre de una dimensión del gráfico de barras o del radar se salta a la pestaña
"Dimensions" con esa dimensión abierta.

**Descargas.** El botón "Download" de la cabecera se ve desde todas las pestañas y
agrupa: informe (PDF, Excel), análisis (JSON, CSV de métricas, de hallazgos y de
comparaciones, XML) y datos en bruto. Cada opción desactivada explica por qué (por
ejemplo, "Available once the analysis is ready.").

**Vista previa sin sesión.** Sigue la misma estructura con datos inventados: una lista
con una sola evaluación de ejemplo ("Sample evaluation") y su detalle con pestañas, con
la etiqueta "Sample data". En el menú de descargas todas las opciones dicen "Log in to
download".

## Dónde cambiar los textos

| Quiero cambiar… | Archivo |
|---|---|
| Las explicaciones del panel lateral (cómo se calcula cada métrica, fuentes), los textos de "cómo leer el gráfico" y los de los iconos (i) | `explanations.js` (`METRIC_HELP`, `CHART_HELP`, `CITATIONS`, `BAND_HELP`…) |
| El título y la frase corta de una tarjeta de métrica | `coreMetrics.js` |
| Los nombres de las pestañas | `AnalysisTabs.jsx` (lista `TABS`) |
| Los nombres de los estados del análisis en la lista ("Ready", "Computing"…) y las opciones de orden | `batchInfo.js` |
| Las opciones del menú de descargas y por qué están desactivadas | `DownloadMenu.jsx` |
| Los datos de la vista previa sin sesión | `sampleAnalysis.js` |

## Qué hace cada archivo

| Archivo | Para qué sirve |
|---|---|
| `../ResultsPage.jsx` | La puerta de entrada. Mira si hay `batchId` en la URL y si hay sesión, y elige qué pintar: `ResultsList` o `ResultsDetail` (con sesión) y `GuestResultsList` o `GuestResultsDetail` (sin sesión). |
| `ResultsList.jsx` | La página `/results`: pide `GET /api/evaluations`, se queda con las analizables y pinta el buscador, el orden y la tabla. También los estados de carga, error y lista vacía. |
| `ResultsTable.jsx` | La tabla de la lista. Toda la fila es clicable; en el móvil las columnas anchas se esconden y sus datos pasan debajo del nombre. |
| `batchInfo.js` | Funciones pequeñas sobre una evaluación (lote): su nombre, si es sintética o parcial, si se puede analizar, los modelos con su color, la etiqueta del estado del análisis, el filtro del buscador y los órdenes. |
| `ResultsDetail.jsx` | La página `/results/:batchId` con sesión: pide `GET /api/evaluations/{id}`, gestiona "no existe", errores y "aún no se puede analizar", carga el análisis con `useBatchAnalysis` y monta la cabecera y las pestañas. |
| `EvaluationHeader.jsx` | La cabecera compacta del detalle (enlace de vuelta, título, datos, etiquetas, modelos y botones). |
| `AnalysisTabs.jsx` | Las pestañas y el panel lateral. Lee y escribe `?tab=` y `?dim=` en la URL y decide qué pestaña pintar. Las pestañas "Findings" y "Strengths & weaknesses" están dentro de este archivo porque son muy cortas. |
| `tabs/OverviewTab.jsx` | Pestaña "Overview". |
| `tabs/DimensionsTab.jsx` | Pestaña "Dimensions": lista de dimensiones, filtro por test y las tarjetas de la dimensión elegida. |
| `tabs/ComparisonTab.jsx` | Pestaña "Model comparison": `BestByUseCase` y la lista "Best model per dimension". |
| `details/DetailDrawer.jsx` | El panel lateral: decide qué contenido mostrar según lo que se ha pulsado (métrica, hallazgo, fortaleza/debilidad o contexto de uso). |
| `details/MetricDetail.jsx` | Contenido del panel para una tarjeta de métrica (explicación, cálculo, cómo leer el gráfico, tabla de valores con IC, notas y fuentes). |
| `details/FindingDetail.jsx` | Contenido del panel para un hallazgo. |
| `details/ProfileDetail.jsx` | Contenido del panel para una fortaleza o debilidad. |
| `details/UseCaseDetail.jsx` | Contenido del panel para un contexto de uso. |
| `details/DetailParts.jsx` | Piezas comunes del panel: cabecera, sección con título, lista de fuentes, lista de puntuaciones y el botón "Open … in Dimensions". |
| `explanations.js` | Todos los textos largos de ayuda (ver "Dónde cambiar los textos"). Las referencias bibliográficas son las mismas que `backend/app/analysis/sources.py`. |
| `HelpTips.jsx` | `InfoTip` (el icono (i) con su tooltip) y `DetailsButton` (la flecha ">" de las tarjetas que abren el panel). |
| `cardClick.js` | Hace que una tarjeta entera sea clicable sin estorbar a los botones que tiene dentro (por ejemplo "Table") ni a quien selecciona texto. |
| `Badges.jsx` | Las etiquetas pequeñas: "Test under review", "Best", banda del efecto, "Synthetic data", "Partial run", "Sample data", estado del análisis y los chips de modelos. |
| `CoreMetricCard.jsx` | La tarjeta de una métrica: título, frase corta, gráfico de puntos (`ForestPlot`) o cifra única, y el gráfico extra si lo tiene. Al hacer clic abre el panel. |
| `DownloadMenu.jsx` | El botón "Download" y su menú. |
| `useDownloads.js` | La lógica de las descargas (informe, análisis y datos en bruto): qué URL pedir, qué nombre dar al archivo y el estado "descargando"/error. |
| `GuestResults.jsx` | La vista previa sin sesión: `GuestResultsList` (lista de ejemplo + presentación del informe) y `GuestResultsDetail` (detalle de ejemplo con pestañas). |
| `useBatchAnalysis.js` | Hook que pide el análisis a la API y decide el estado: `loading`, `pending` (se está calculando; consulta cada 3 s), `missing` (evaluación antigua sin análisis: botón "Analyze now"), `error` (el análisis falló: botón "Recompute"), `failed` (no se pudo cargar) o `ready`. También expone `recompute()`. |
| `analysisApi.js` | Las llamadas HTTP: análisis del lote, vista de cada modelo, recalcular y las URL de exportación y del informe (`analysisReportPath`). Un 404 "Analysis is not available yet." se convierte en el estado `missing`. |
| `analysisModel.js` | El adaptador. Convierte las respuestas de la API en un único objeto (`buildViewModel`) que los componentes solo tienen que pintar: modelos con su color, puntuaciones por dimensión, secciones con sus métricas, hallazgos, fortalezas, notas de validez… Ningún componente lee la API directamente. |
| `coreMetrics.js` | El registro de las 27 métricas principales: título, explicación de una línea, formato, tests, de dónde sacar los números (`rows`), escala del eje y gráfico extra opcional (`chart`). **Es el único archivo que hay que tocar para cambiar qué se muestra en una tarjeta.** |
| `format.js` | Cómo se escriben los números: porcentajes, puntos ("+7 pts"), signo menos tipográfico, intervalos de confianza, fechas y las etiquetas de tamaño del efecto. |
| `BestByUseCase.jsx` | La sección "Best model by use case" (CU 7.4): una tarjeta pequeña por contexto de uso con su título, sus dimensiones (con borde discontinuo si no se evaluaron), el ganador con el color de su modelo o "No clear winner", y la explicación que escribe la API. Solo aparece con 2 modelos o más. |
| `ResultsCharts.jsx` | Las tarjetas grandes: `ChartCard` (marco con título, icono (i) y acción opcional), `ScoreByDimension` (barras por modelo con bigotes del IC y la etiqueta verde "Best"; los nombres de dimensión son botones), `KeyFindings` y `KeyFindingsSummary` (todos los hallazgos o los 4 primeros), `StrengthsWeaknesses` y `ReportFeature` (presentación del informe para quien no ha iniciado sesión: su botón lleva a "Log in"). |
| `ProfileRadar.jsx` | El radar del perfil cognitivo (una forma por modelo). Los nombres de dimensión se pueden pulsar (ratón o teclado) para ir a la pestaña "Dimensions". |
| `MiniCharts.jsx` | Los gráficos pequeños de las tarjetas: `ForestPlot` (punto + intervalo por modelo y fila), `LineChart`, `SerialPositionChart`, `ReliabilityDiagram` y `Heatmap`. Todos tienen tooltip y un botón "Table" con los datos exactos (`ChartFrame`, que también pone el icono (i) junto al título). |
| `chartData.js` | Funciones que preparan las tablas de los gráficos (separadas para que el linter no se queje). |
| `AnalysisStates.jsx` | Lo que se ve cuando todavía no hay análisis: calculando, sin analizar, error. |
| `sampleAnalysis.js` | Datos de ejemplo, solo para la vista previa sin sesión. Las puntuaciones de los 3 modelos de ejemplo en las 9 dimensiones están escritas a mano en una tabla (`SAMPLE_SCORES`), elegidas para que se vean todos los casos: modelos "Best", dimensiones sin ganador claro y contextos de uso con ganador y empatados. Incluye un ejemplo de "Best" y de los contextos de uso: como los datos de ejemplo no tienen intervalos, ahí una ventaja de 8 puntos hace de "ventaja clara". La regla real solo está en el backend. También define la evaluación de ejemplo de la lista (`SAMPLE_BATCH`) y unas tarjetas de métricas inventadas para la pestaña "Dimensions" (sin gráfico extra). |
| `results.css` | Estilos. Prefijos: `results-*` (tarjetas generales), `rm-*` (tarjetas de métricas), `rc-*` (gráficos pequeños), `rl-*` (lista), `rh-*` (cabecera del detalle), `rv-*` (pestañas y Overview), `rd-*` (pestaña Dimensions), `rx-*` (panel lateral). |
| `../evaluations/exportFormats.js` | Los formatos de los datos en bruto (JSON Lines, CSV, Excel) y su URL. Lo comparten el menú "Export" de la página de la evaluación y el menú "Download" de resultados. |

Archivos que ya no existen: `DimensionSections.jsx` (sustituido por
`tabs/DimensionsTab.jsx`, `CoreMetricCard.jsx` y `Badges.jsx`) y `ExportPanel.jsx`
(sustituido por `DownloadMenu.jsx` y `useDownloads.js`). El selector de evaluación
(`BatchPicker`) también desapareció: ahora se elige en la lista.

## Cómo viajan los datos de la API a cada gráfico

```
GET /api/evaluations/{lote}/analysis            → resumen del lote (estado, puntuaciones,
                                                   hallazgos clave, comparaciones)
GET /api/evaluations/{lote}/analysis/{eval_id}   → vista completa de un modelo (una por
                                                   modelo terminado, en paralelo)
            │
            ▼
useBatchAnalysis.js   decide el estado y guarda las respuestas
            │
            ▼
analysisModel.js      normalizeEvaluation(): pasa cada vista de modelo a la forma del
                      documento de análisis (tests → métricas y series)
                      buildViewModel(): junta todos los modelos y prepara:
                        • dimensions  → ScoreByDimension y ProfileRadar
                          (dimension.best = mejor modelo, de best_by_dimension)
                        • useContexts → BestByUseCase (de use_contexts)
                        • modelFindings / comparisonFindings → KeyFindings
                        • profiles    → StrengthsWeaknesses
                        • sections    → DimensionsTab (una por dimensión)
            │
            ▼
coreMetrics.js        para cada sección, sus 3 métricas: rows(doc) busca los números
                      en el documento de cada modelo; chart indica qué serie dibujar
            │
            ▼
AnalysisTabs.jsx → OverviewTab / DimensionsTab / ComparisonTab / …
DimensionsTab.jsx → CoreMetricCard → ForestPlot / LineChart / Heatmap / …
                      (clic en la tarjeta → DetailDrawer → MetricDetail)
```

Detalles importantes:

- Las puntuaciones de dimensión y de test llegan de la API en escala **0–100**; el
  adaptador las divide entre 100 para trabajar siempre en 0–1, y `formatScore` las vuelve
  a escribir como 0–100.
- Los valores de las métricas llegan en su propia unidad (proporción 0–1, índice con
  signo, d′, pendiente…). `format` en `coreMetrics.js` decide cómo se escriben.
- Si una fila tiene pocos datos (`status` distinto de `ok`) se dibuja con un punto hueco
  y la etiqueta "Few data".
- Los colores de los modelos están en `MODEL_COLORS` (`analysisModel.js`) y los de las
  dimensiones en `../dimensionColors.js`.

## Cómo añadir o cambiar un gráfico

### Cambiar los números de una tarjeta

Edita la entrada de la métrica en `coreMetrics.js`:

- `rows(doc)` devuelve las filas de la tarjeta. Usa los ayudantes `single`, `perTest`,
  `metricsBy` y `findMetric` para buscar una métrica por test, id y desglose
  (`breakdown`).
- `scale` fija el eje del gráfico de puntos (`min`, `max`, `zero`; `symmetric: true` para
  índices con signo).
- `format` elige el formato (`percent`, `points`, `signed`, `number`, `items`).

### Añadir un gráfico extra a una tarjeta

1. Comprueba que la serie existe en la vista del modelo (`series[]`, con su `test_key`
   y `series_id`; por ejemplo `kv.accuracy_by_position`).
2. En la entrada de `coreMetrics.js` añade `chart`, por ejemplo:

   ```js
   chart: {
     type: 'line',                 // 'line' | 'heatmap' | 'serial' | 'reliability'
     testKey: 'ATE-04',
     seriesId: 'kv.accuracy_by_position',
     line: 'Accuracy',             // nombre de la línea dentro de la serie
     title: 'Accuracy by position of the key',
     xLabel: 'Position of the key (1 = first)',
     yFormat: 'percent',
     yDomain: [0, 1],
   },
   ```

3. Si es un tipo de gráfico nuevo, créalo en `MiniCharts.jsx` siguiendo los existentes:
   envuélvelo en `ChartFrame` (título + botón "Table"), usa `ChartTip` para el tooltip,
   pon un `aria-label` y añade la rama correspondiente en `MetricChart`
   (`CoreMetricCard.jsx`). Añade también su texto de ayuda en `CHART_HELP`
   (`explanations.js`) y pásalo como `info`.

Reglas de estilo de los gráficos: líneas de 2 px, marcadores de al menos 8 px, los
colores de los modelos siempre en el mismo orden, un solo eje Y, una leyenda cuando
hay dos modelos o más, y siempre una vista de tabla con los valores exactos.

### Añadir una tarjeta nueva (fuera de las métricas)

Crea el componente en `ResultsCharts.jsx` usando `ChartCard`, saca sus datos de
`buildViewModel` (añade allí el campo que necesites) y colócalo en la pestaña que
corresponda (`tabs/…` o `AnalysisTabs.jsx`).

### Añadir una pestaña

Añade una entrada a `TABS` en `AnalysisTabs.jsx` (`value`, `label` y `multiOnly: true`
si solo tiene sentido con 2 modelos o más) y su bloque `{tab === '…' && (…)}`
dentro del `tabpanel` del mismo archivo.

## Cómo probar la página en local

1. Genera datos sintéticos con el generador del backend en una **base de datos de
   usar y tirar** (nunca en `aistress`).
2. Arranca la API apuntando a esa base de datos y `npm --prefix frontend run dev`.
3. Abre `/results`, entra en una evaluación y prueba cada pestaña, el panel lateral
   (clic en una tarjeta), los iconos (i), el menú "Download" y la vista de móvil
   (unos 390 px de ancho). Cierra sesión para ver la vista previa con datos de ejemplo.
4. Comprueba `npm --prefix frontend run lint` y `npm --prefix frontend run build`.
