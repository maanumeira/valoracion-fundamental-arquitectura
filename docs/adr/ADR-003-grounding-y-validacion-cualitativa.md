# ADR-003 — Grounding obligatorio y validación determinista de la capa cualitativa

- **Estado:** Aceptada
- **Ámbito:** Síntesis cualitativa (`qualitative`), persistencia *append-only*, interfaz de ficha

## Contexto

Confiar en que un prompt diga *«cita siempre tus fuentes»* no es una garantía de ingeniería. En la práctica, un LLM puede:

- Inventar una URL plausible que nunca apareció en la búsqueda.
- Citar un documento con una fecha futura o mal formada.
- Mezclar hechos verificables con opiniones subjetivas sin distinguirlos.
- Devolver texto excesivo, vacío o con elementos duplicados.

En un contexto de análisis financiero, presentar una afirmación con un enlace roto o inventado es peor que omitirla, porque genera una falsa sensación de rigor.

## Decisión

Toda salida cualitativa del LLM atraviesa un **filtro determinista en código** antes de aceptarse o persistirse:

1. **Lista blanca estricta de URLs (grounding):** cada punto cualitativo debe incluir una URL (`http://` o `https://`) que coincida exactamente con una de las URLs devueltas por la herramienta de búsqueda en esa misma ejecución. Si la URL no está en el conjunto permitido, el código descarta el punto.
2. **Transparencia sobre descartes:** el filtro contabiliza cuántos puntos fueron rechazados (`discarded_count`) y expone ese contador en la respuesta para que el usuario sepa si parte de la síntesis no pasó la validación.
3. **Validación estructural en código:**
   - Normalización de espacios y rechazo de campos vacíos o que excedan límites de longitud.
   - Validación estricta de fechas reales en formato ISO (`YYYY`, `YYYY-MM` o `YYYY-MM-DD`) que no sean posteriores a la fecha actual.
   - Deduplicación preservando orden y aplicación de máximos por sección (negocio, sector, ventaja competitiva, riesgos).
   - Etiquetado explícito de juicios subjetivos (`is_opinion: bool`) únicamente donde corresponde (ventaja competitiva).
4. **Umbral mínimo de utilidad:** si tras el filtrado no queda al menos un punto válido de negocio y uno de riesgos, la ejecución se marca como fallida y se conserva intacta la última síntesis válida persistida.
5. **Auditoría *append-only*:** las síntesis válidas se persisten en una tabla que rechaza `UPDATE`, `DELETE` y `TRUNCATE`, conservando fecha de ejecución y ejercicio contable de referencia para avisar cuando existen cuentas anuales más recientes.

## Alternativas descartadas

- **Confiar solo en JSON Schema / *structured outputs* del proveedor:** garantiza tipos de campo, pero no verifica que una URL sea real ni que haya salido de las fuentes consultadas en esa sesión.
- **Descartar silenciosamente los puntos inválidos sin informar al usuario:** oculta degradaciones del modelo o de la búsqueda; exponer `discarded_count` permite detectar rápidamente si la calidad cae.
- **Usar los riesgos cualitativos para ajustar automáticamente la valoración:** introduce doble conteo con lo que ya reflejan los estados financieros y rompe la separación definida en `ADR-001`.

## Consecuencias y riesgos

- **Ventajas:** elimina por construcción las citas inventadas y los formatos corruptos; hace visible cualquier pérdida de calidad; protege el estado previo ante respuestas pobres.
- **Limitación conocida y *trade-offs*:**
  - Comprobar que la URL existía en los resultados de búsqueda no prueba por sí solo que el contenido de la página respalde cada matiz de la frase. Por eso el enlace siempre se muestra junto al texto y las cifras citadas en narrativa jamás alimentan cálculos.
  - El cotejo exacto (*exact match*) de URLs puede provocar falsos negativos ocasionales si el modelo normaliza una barra final (`/`) o limpia parámetros de seguimiento (`utm_*`). Se acepta este *trade-off* conservador a cambio de no relajar la validación con heurísticas permisivas.

## Criterios de verificación

- **Verificado en este repositorio ([`tests/test_grounding_and_budget.py`](../../tests/test_grounding_and_budget.py)):**
  - Un punto con una URL válida en formato pero ausente de las URLs devueltas por la búsqueda es descartado e incrementa `discarded_count`.
  - Se validan fechas imposibles/futuras, longitudes máximas (`600`/`200`), `is_opinion` booleano en ventaja, secciones `null`/malformadas y recortes por límite (`4/4/4/6`) sin inflar `discarded_count`.
  - Si tras el filtro falta negocio o riesgos, se lanza `InsufficientGroundedDataError` y no se sobrescribe el estado previo.
- **Verificado en el repositorio privado:** persistencia en tabla PostgreSQL *append-only* con trigger que rechaza `UPDATE`, `DELETE` y `TRUNCATE`.
