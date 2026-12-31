# Valoración fundamental + LLM: arquitectura de frontera estricta

> Repositorio público de arquitectura, decisiones de diseño (ADRs), especificaciones (specs) y contratos ejecutables de un proyecto personal de valoración fundamental de empresas.
>
> **Nota de alcance:** el código propietario de valoración, las fuentes de datos reales y las credenciales permanecen en un repositorio privado. Este repositorio recoge los patrones de arquitectura, los contratos entre capas y los tests deterministas que garantizan la separación entre cálculo e IA.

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
    D -. "Sin acceso a modificar cálculos" .-> B
```

- **Capa determinista (`contracts/quantitative.py`):** normaliza métricas, trabaja en aritmética decimal exacta (`Decimal`) y expone un contrato inmutable. No importa ningún módulo de IA ni depende de la red.
- **Capa probabilística (`contracts/qualitative.py`):** sintetiza negocio, sector, ventaja competitiva y riesgos a partir de fuentes externas. Todo punto exige fecha válida y una URL verificada contra la lista real devuelta por la herramienta de búsqueda; lo que no pasa el filtro se descarta antes de persistir y queda contabilizado.
- **Composición unidireccional (`contracts/dossier.py`):** la ficha final junta ambas capas en solo lectura. Un fallo, un corte de presupuesto o una respuesta parcial de la IA jamás altera ni bloquea el cálculo cuantitativo.

## Qué encontrarás en este repositorio

| Ruta | Contenido |
| --- | --- |
| [`docs/adr/`](docs/adr/) | 4 Architecture Decision Records sanitizados con contexto, decisión, alternativas descartadas, riesgos y criterios de verificación. |
| [`docs/specs/SPEC-001-sintesis-negocio-y-riesgos.md`](docs/specs/SPEC-001-sintesis-negocio-y-riesgos.md) | Ejemplo de diseño dirigido por especificaciones (SDD) previo a la implementación: criterios verificables, contrato, persistencia *append-only* y casos límite. |
| [`contracts/`](contracts/) | Contratos ejecutables en Python estándar (`dataclasses` inmutables, `Decimal`, `Protocol`) que modelan la frontera entre cálculo, grounding cualitativo y control de presupuesto. |
| [`tests/`](tests/) | Suite determinista sin llamadas a red ni a modelos reales: incluye un test de arquitectura por `ast`, pruebas de *grounding* sobre respuestas grabadas y verificación *fail-closed* del tope de gasto. |

### ADRs incluidos

1. [`ADR-001`](docs/adr/ADR-001-separacion-calculo-e-ia.md): Separación estricta entre cálculo determinista y síntesis con LLM.
2. [`ADR-002`](docs/adr/ADR-002-aislamiento-fuentes-y-tests-deterministas.md): Aislamiento de fuentes de mercado y suite de tests determinista con respuestas grabadas.
3. [`ADR-003`](docs/adr/ADR-003-grounding-y-validacion-cualitativa.md): Grounding obligatorio, filtrado determinista de citas y trazabilidad en la capa cualitativa.
4. [`ADR-004`](docs/adr/ADR-004-aislamiento-llm-presupuesto-y-sandbox.md): Aislamiento de la capa de IA, control de gasto *fail-closed* y lectura de documentos en sandbox sin red.

## Cómo ejecutar los tests (cero dependencias externas)

Los contratos y tests usan únicamente la biblioteca estándar de Python 3.11+ y datos sintéticos grabados en [`tests/fixtures/acme_recorded_session.json`](tests/fixtures/acme_recorded_session.json). No requieren claves de API ni conexión a internet.

```bash
# Con pytest (si lo tienes instalado)
pytest -v

# O directamente con Python estándar (cero instalaciones)
python3 -m unittest discover -s tests -v

# Lint y formato (opcional, si tienes ruff)
ruff check . && ruff format --check .
```

## Metodología de trabajo

El proyecto real sigue un ciclo repetible para evitar que la separación de capas se degrade al añadir funcionalidades:

1. **Spec antes de código:** cada cambio define objetivo, criterios verificables, contrato de datos, tabla de decisiones afectadas y casos límite.
2. **ADRs vivos:** cada decisión estructural documenta alternativas descartadas, qué puede salir mal y qué condiciones obligarían a reabrirla.
3. **TDD y tests deterministas:** la suite automática corre siempre en local sin tocar APIs externas, modelos ni base de datos de producción. Los contratos de frontera (por ejemplo, que el motor de cálculo nunca importe el módulo de IA) se verifican en cada ejecución.
4. **Persistencia *append-only*:** las síntesis cualitativas y el histórico de análisis se guardan como registros inmutables para conservar auditoría temporal.

## Licencia

[MIT](LICENSE)
