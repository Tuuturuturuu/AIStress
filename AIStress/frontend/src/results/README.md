# Página de resultados (`/results`)

Esta carpeta contiene todo lo que dibuja la página de resultados: la puntuación por
dimensión, el perfil cognitivo, los hallazgos clave, las 27 métricas principales
(3 por dimensión), las fortalezas y debilidades y las descargas.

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

## Qué hace cada archivo

| Archivo | Para qué sirve |
|---|---|
| `../ResultsPage.jsx` | La página. Sin sesión muestra la vista previa con datos de ejemplo. Con sesión carga las evaluaciones terminadas, el selector de evaluación (`BatchPicker`) y el análisis (`BatchAnalysis`). |
| `useBatchAnalysis.js` | Hook que pide el análisis a la API y decide el estado: `loading`, `pending` (se está calculando; consulta cada 3 s), `missing` (evaluación antigua sin análisis: botón "Analyze now"), `error` (el análisis falló: botón "Recompute"), `failed` (no se pudo cargar) o `ready`. También expone `recompute()`. |
| `analysisApi.js` | Las llamadas HTTP: análisis del lote, vista de cada modelo, recalcular y las URL de exportación y del informe (`analysisReportPath`). Un 404 "Analysis is not available yet." se convierte en el estado `missing`. |
| `analysisModel.js` | El adaptador. Convierte las respuestas de la API en un único objeto (`buildViewModel`) que los componentes solo tienen que pintar: modelos con su color, puntuaciones por dimensión, secciones con sus métricas, hallazgos, fortalezas, notas de validez… Ningún componente lee la API directamente. |
| `coreMetrics.js` | El registro de las 27 métricas principales: título, explicación de una línea, formato, tests, de dónde sacar los números (`rows`), escala del eje y gráfico extra opcional (`chart`). **Es el único archivo que hay que tocar para cambiar qué se muestra en una tarjeta.** |
| `format.js` | Cómo se escriben los números: porcentajes, puntos ("+7 pts"), signo menos tipográfico, intervalos de confianza, fechas y las etiquetas de tamaño del efecto. |
| `BestByUseCase.jsx` | La sección "Best model by use case" (CU 7.4): una tarjeta pequeña por contexto de uso con su título, sus dimensiones (con borde discontinuo si no se evaluaron), el ganador con el color de su modelo o "No clear winner", y la explicación que escribe la API. Solo aparece con 2 modelos o más. |
| `ResultsCharts.jsx` | Las tarjetas grandes: `ScoreByDimension` (barras por modelo con bigotes del IC y la etiqueta verde "Best" en el mejor modelo de cada dimensión), `KeyFindings` (hallazgos con "Possible explanation" y fuentes), `StrengthsWeaknesses` y `ReportFeature` (vista previa del informe para quien no ha iniciado sesión: su botón lleva a "Log in"). |
| `ProfileRadar.jsx` | El radar del perfil cognitivo (una forma por modelo). |
| `DimensionSections.jsx` | La parte "By dimension": filtro por dimensión y por test (CU 6.5), una sección plegable por dimensión con sus tests, notas de validez y las 3 tarjetas de métricas (`CoreMetricCard`). También `DraftChip`, `BandChip` y `BestMark` (la etiqueta verde "Best", que también sale en la cabecera de cada sección). |
| `MiniCharts.jsx` | Los gráficos pequeños de las tarjetas: `ForestPlot` (punto + intervalo por modelo y fila), `LineChart`, `SerialPositionChart`, `ReliabilityDiagram` y `Heatmap`. Todos tienen tooltip y un botón "Table" con los datos exactos (`ChartFrame`). |
| `chartData.js` | Funciones que preparan las tablas de los gráficos (separadas para que el linter no se queje). |
| `AnalysisStates.jsx` | Lo que se ve cuando todavía no hay análisis: calculando, sin analizar, error. |
| `ExportPanel.jsx` | El bloque "Download" (CU 5.8): análisis en JSON / CSV / XML, datos en bruto (CU 6.4, reutiliza `ExportMenu`) y el informe (CU 6.3) con los botones "Download PDF report" y "Download Excel report". Mientras se prepara el archivo el botón muestra un círculo de carga; si falla, sale un aviso rojo abajo. Los botones están desactivados (`reportReady`) hasta que todos los modelos han terminado y ningún análisis se está calculando. |
| `sampleAnalysis.js` | Datos de ejemplo, solo para la vista previa sin sesión. Incluye un ejemplo de "Best" y de los contextos de uso: como los datos de ejemplo no tienen intervalos, ahí una ventaja de 8 puntos hace de "ventaja clara". La regla real solo está en el backend. |
| `results.css` | Estilos. Prefijos: `results-*` (tarjetas generales), `rm-*` (secciones y tarjetas de métricas), `rc-*` (gráficos pequeños). |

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
                        • sections    → DimensionSections (una por dimensión)
            │
            ▼
coreMetrics.js        para cada sección, sus 3 métricas: rows(doc) busca los números
                      en el documento de cada modelo; chart indica qué serie dibujar
            │
            ▼
DimensionSections.jsx → CoreMetricCard → ForestPlot / LineChart / Heatmap / …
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
   (`DimensionSections.jsx`).

Reglas de estilo de los gráficos: líneas de 2 px, marcadores de al menos 8 px, los
colores de los modelos siempre en el mismo orden, un solo eje Y, una leyenda cuando
hay dos modelos o más, y siempre una vista de tabla con los valores exactos.

### Añadir una tarjeta nueva (fuera de las métricas)

Crea el componente en `ResultsCharts.jsx` usando `ChartCard`, saca sus datos de
`buildViewModel` (añade allí el campo que necesites) y colócalo en `BatchAnalysis`
dentro de `../ResultsPage.jsx`.

## Cómo probar la página en local

1. Genera datos sintéticos con el generador del backend en una **base de datos de
   usar y tirar** (nunca en `aistress`).
2. Arranca la API apuntando a esa base de datos y `npm --prefix frontend run dev`.
3. Comprueba `npm --prefix frontend run lint` y `npm --prefix frontend run build`.
