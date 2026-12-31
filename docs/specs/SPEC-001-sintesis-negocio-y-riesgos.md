# SPEC-001 — Síntesis cualitativa de negocio, sector y riesgos con grounding

- **Estado:** Referencia sanitizada (ejemplo de Spec-Driven Development)
- **ADRs relacionados:** [`ADR-001`](../adr/ADR-001-separacion-calculo-e-ia.md), [`ADR-003`](../adr/ADR-003-grounding-y-validacion-cualitativa.md), [`ADR-004`](../adr/ADR-004-aislamiento-llm-presupuesto-y-sandbox.md)

## 1. Objetivo

Complementar la ficha cuantitativa de una empresa con un resumen estructurado y auditable de cuatro dimensiones: **negocio**, **sector**, **ventaja competitiva** y **riesgos a largo plazo**, sin que ninguna salida del LLM pueda alterar las métricas ni la valoración calculadas por código.

```text
Solicitud (ISIN) ─► Valida formato y concurrencia ─► 202 Accepted (proceso asíncrono)
                      ├─ Paso 1: Capa IA busca y sintetiza (sin cifras del motor)
                      ├─ Paso 2: Filtro determinista (URLs en allowlist, fechas, límites)
                      └─ Paso 3: Persistencia append-only (o fallo sin borrar lo previo)
```

## 2. Criterios verificables

### Entrada y aislamiento
1. **Prompt sin cifras del motor:** la petición a la capa de IA incluye únicamente la fecha actual y metadatos identificativos (`isin`, `ticker`, `name`, `sector`, `country`). Nunca recibe ratios, notas ni valoraciones calculadas por el motor cuantitativo.
2. **Invariancia del núcleo financiero:** consultar la valoración cuantitativa antes y después de guardar una síntesis cualitativa devuelve resultados idénticos.

### Validación y grounding
3. **Condiciones para aceptar un punto:** un punto solo se conserva si cumple todas estas reglas:
   - todos los campos de texto, normalizados (espacios múltiples colapsados y extremos recortados), son no vacíos;
   - `summary` y `impact` no superan 600 caracteres; `risk_name`, `horizon` y `source_name` no superan 200;
   - `published_date` es una fecha ISO real (`YYYY`, `YYYY-MM` o `YYYY-MM-DD`, año `>= 1900`) no posterior a la fecha de ejecución;
   - `source_url` empieza por `http://` o `https://` y pertenece exactamente al conjunto de URLs devueltas por la herramienta de búsqueda en esa misma ejecución;
   - en ventaja competitiva, `is_opinion` es booleano explícito.
4. **Orden, deduplicación y máximos:** se preserva el orden original sin duplicados por sección, con máximos de 4 puntos en negocio, 4 en sector, 4 en ventaja competitiva y 6 en riesgos. `discarded_count` contabiliza exclusivamente los puntos que incumplieron el criterio 3.
5. **Umbral mínimo:** si tras el filtro no queda al menos 1 punto de negocio y 1 de riesgos, la operación falla con error controlado y no sobrescribe el último estado válido.

### Control operativo y presupuesto
6. **Tope de gasto *fail-closed*:** antes de invocar al proveedor LLM, el guardián de presupuesto verifica `spent + in_flight + worst_case_cost <= monthly_cap` con reserva atómica previa. Si lo excede, rechaza la llamada localmente sin tocar red.
7. **Concurrencia acotada:** solo se permite una síntesis en vuelo a la vez por tarea; peticiones concurrentes reciben `409 Conflict` con estado claro.

## 3. Contrato de datos

Implementado como contratos ejecutables en [`contracts/qualitative.py`](../../contracts/qualitative.py) y [`contracts/dossier.py`](../../contracts/dossier.py):

- `SourceClaim`: `summary`, `published_date`, `source_name`, `source_url`, `is_opinion`
- `RiskClaim`: `risk_name`, `impact`, `horizon`, `published_date`, `source_name`, `source_url`
- `QualitativeBrief`: `isin`, `generated_at`, `reference_fiscal_year`, `business`, `sector`, `moat`, `risks`, `discarded_count`
- `CompanyDossier`: composición inmutable de `QuantitativeSnapshot`, `QualitativeBrief | None` y `qualitative_error: str | None`
- `build_company_dossier`: orquestador de referencia que consume `MarketDataPort`, `QualitativeLLMPort` y `MonthlyBudgetGuard` con degradación controlada

## 4. Persistencia y capa HTTP (repositorio privado)

En la aplicación privada de producción, esta especificación se respalda en:

- Validación de formato ISIN y concurrencia acotada (`409 Conflict`) en el endpoint asíncrono (`202 Accepted`).
- Tabla *append-only* en PostgreSQL (`id`, `isin`, `created_at`, `schema_version`, `model_id`, `reference_fiscal_year`, `payload jsonb`), índice por `(isin, created_at DESC)` y trigger de solo inserción que rechaza `UPDATE`, `DELETE` y `TRUNCATE`.

## 5. Casos límite

- **Cuentas anuales más recientes:** si la ficha cuantitativa dispone de un ejercicio anual posterior a `reference_fiscal_year`, la interfaz muestra un aviso sugiriendo refrescar la síntesis.
- **Corte de red o error del proveedor a mitad de ejecución:** se libera el bloqueo de concurrencia, se registra el error y la ficha conserva visible la última síntesis válida.
- **Puntos descartados > 0:** la interfaz informa de cuántos puntos fueron filtrados por no superar la validación de fuente.

## 6. Plan de verificación

- **Suite automática determinista:** ejecutada sobre un fixture grabado ([`tests/fixtures/acme_recorded_session.json`](../../tests/fixtures/acme_recorded_session.json)) y adaptadores falsos, sin llamadas de red ni al modelo real.
- **Qué cubre:** invariancia del motor cuantitativo, test `ast` de fronteras de importación, filtrado de URLs no autorizadas, fechas futuras, deduplicación/máximos y bloqueo *fail-closed* de presupuesto.
- **Qué NO cubre automáticamente:** la verificación semántica completa de que la página externa respalde cada matiz redactado; por eso la trazabilidad con enlace visible y la exclusión de cálculos son obligatorias.
