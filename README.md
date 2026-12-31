# Valoración fundamental + LLM: arquitectura de frontera estricta

> Repositorio público de arquitectura, decisiones de diseño (ADRs), especificaciones (specs) y contratos ejecutables de un proyecto personal de valoración fundamental de empresas.
>
> **Nota de alcance:** el código propietario de valoración, las fuentes de datos reales y las credenciales permanecen en un repositorio privado. Este repositorio recoge los patrones de arquitectura, los contratos ejecutables entre capas y los tests deterministas que verifican la separación entre cálculo e IA.

## El problema

En análisis fundamental, quedarse solo con los estados financieros deja media película fuera: los números explican el histórico, pero no cómo se sostiene el negocio, qué riesgos aparecen en los informes oficiales ni qué está cambiando en el sector.

Un LLM encaja bien para digerir documentación larga y sintetizar esa capa cualitativa, pero integrarlo sin separación de responsabilidades introduce fallos inaceptables en software financiero: redondeos silenciosos, mezcla de ejercicios fiscales o afirmaciones convincentes sin fuente verificable.

## Principio rector: frontera unidireccional

Toda la aplicación gira en torno a una regla verificada por contrato y por tests: **el código calcula y el modelo sintetiza**.

```mermaid
flowchart LR
    A["Fuentes financieras"] --> B["Motor cuantitativo (Python + PostgreSQL)"]
    C["Informes y noticias"] --> D["Capa cualitativa (LLM + filtro de grounding)"]
    B --> E["Ficha única auditable"]
    D --> E
    D -.->|Sin acceso a modificar cálculos| B
```

- **Capa determinista (`contracts/quantitative.py`):** normaliza métricas, opera en aritmética decimal exacta (`Decimal`), rechaza `NaN`/`Infinity` en *fail-closed* y devuelve snapshots inmutables. Un test `ast` por *allowlist* garantiza que solo importa módulos puros de la stdlib.
- **Capa probabilística (`contracts/qualitative.py`):** sintetiza negocio, sector, ventaja competitiva y riesgos. Todo punto exige fecha ISO real no futura y una URL verificada contra la lista exacta devuelta por la búsqueda de esa sesión; lo que no supera el filtro se descarta antes de persistir y queda contabilizado en `discarded_count`.
- **Orquestación y presupuesto (`contracts/dossier.py`, `contracts/ports.py`):** `build_company_dossier` compone ambas capas mediante protocolos (`MarketDataPort`, `QualitativeLLMPort`) y `MonthlyBudgetGuard` (con bloqueo `threading.Lock`, reserva previa anti-TOCTOU y ventana mensual). Si la IA falla o se alcanza el tope de gasto, la ficha degrada con gracia y el cálculo cuantitativo permanece intacto.

## Ejemplo de ficha de salida (fixture sintético `ACME`)

Al ejecutar el flujo completo sobre [`tests/fixtures/acme_recorded_session.json`](tests/fixtures/acme_recorded_session.json) (empresa ficticia `ACME Industrial Systems Corp.`):

- **Capa cuantitativa (código determinista, FY 2025):**
  - Margen operativo: `18,50 %` · Margen neto: `13,20 %` · Margen FCF: `15,40 %`
  - Deuda neta: `120,00 M USD` · FCF por acción: `3,08 USD`
- **Capa cualitativa (LLM + filtro determinista de grounding):**
  - **Negocio:** *Designs and maintains industrial automation hardware under multi-year service contracts.* (ACME Annual Report 2025 · `2026-02-20` · URL verificada)
  - **Ventaja competitiva (`is_opinion: true`):** *High switching costs tied to proprietary spare-parts calibration and multi-year maintenance SLAs.* (URL verificada)
  - **Riesgos:** *Customer concentration — Top five industrial accounts represent a material share of recurring maintenance renewals.* (plazo 2–4 años · URL verificada)
  - **Auditoría del filtro:** `2 puntos descartados` automáticamente (1 URL inventada no presente en la búsqueda + 1 fecha futura `2099-01-01`). Ninguna cifra narrativa toca el motor cuantitativo.

## Qué encontrarás en este repositorio

| Ruta | Contenido |
| --- | --- |
| [`docs/adr/`](docs/adr/) | 4 Architecture Decision Records sanitizados con contexto, decisión, alternativas descartadas, riesgos y separación explícita entre lo verificado aquí y en el repo privado. |
| [`docs/specs/SPEC-001-sintesis-negocio-y-riesgos.md`](docs/specs/SPEC-001-sintesis-negocio-y-riesgos.md) | Ejemplo de diseño dirigido por especificaciones (SDD) previo a la implementación: criterios verificables, contrato, persistencia *append-only* y casos límite. |
| [`contracts/`](contracts/) | Contratos y orquestador ejecutables en Python estándar (`dataclasses` inmutables, `Decimal`, `Protocol`, `MonthlyBudgetGuard` thread-safe). |
| [`tests/`](tests/) | Suite determinista de 18 tests sin red ni modelo real: test `ast` por *allowlist*, casos borde (`NaN`, `null`, longitudes, fechas), concurrencia TOCTOU y flujo completo con adaptadores falsos. |
| [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | Pipeline de CI con `ruff`, `unittest` y `pytest` en Python 3.11 y 3.12. |

### ADRs incluidos

1. [`ADR-001`](docs/adr/ADR-001-separacion-calculo-e-ia.md): Separación estricta entre cálculo determinista y síntesis con LLM.
2. [`ADR-002`](docs/adr/ADR-002-aislamiento-fuentes-y-tests-deterministas.md): Aislamiento de fuentes de mercado y suite de tests determinista con respuestas grabadas.
3. [`ADR-003`](docs/adr/ADR-003-grounding-y-validacion-cualitativa.md): Grounding obligatorio, filtrado determinista de citas y trazabilidad en la capa cualitativa.
4. [`ADR-004`](docs/adr/ADR-004-aislamiento-llm-presupuesto-y-sandbox.md): Aislamiento de la capa de IA, control de gasto *fail-closed* y lectura de documentos en sandbox sin red.

## Cómo ejecutar los tests (cero dependencias externas)

Los contratos y tests usan únicamente la biblioteca estándar de Python 3.11+ y datos sintéticos grabados. No requieren claves de API ni conexión a internet.

```bash
# Con Python estándar (cero instalaciones)
python3 -m unittest discover -s tests -v

# O con pytest (si lo tienes instalado)
pytest -v

# Lint y formato (opcional, si tienes ruff)
ruff check . && ruff format --check .
```

## Metodología de trabajo

El proyecto real sigue un ciclo repetible para evitar que la separación de capas se degrade al añadir funcionalidades:

1. **Spec antes de código:** cada cambio define objetivo, criterios verificables, contrato de datos, decisiones afectadas y casos límite.
2. **ADRs vivos:** cada decisión estructural documenta alternativas descartadas, qué puede salir mal y qué condiciones obligarían a reabrirla.
3. **TDD y tests deterministas:** la suite automática corre siempre en local sin tocar APIs externas, modelos ni base de datos de producción. Las fronteras de importación y el presupuesto *fail-closed* se verifican en cada ejecución.
4. **Persistencia *append-only*:** las síntesis cualitativas y el histórico de análisis se guardan como registros inmutables para conservar auditoría temporal.

## Licencia

[MIT](LICENSE)
