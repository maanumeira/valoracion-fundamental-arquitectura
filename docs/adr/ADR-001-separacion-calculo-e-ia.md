# ADR-001 — Separación estricta entre cálculo determinista y síntesis con LLM

- **Estado:** Aceptada
- **Ámbito:** Motor cuantitativo (`valuation`), capa de IA (`ai`), composición de ficha (`dossier`)

## Contexto

Una herramienta de valoración fundamental necesita dos tipos de información de naturaleza opuesta:

1. **Datos estructurados y cálculos reproducibles:** estados financieros históricos, normalización contable, ratios, flujo de caja y valoración.
2. **Contexto cualitativo no estructurado:** modelo de negocio, riesgos regulatorios o competitivos, noticias recientes y selección inicial de comparables.

Permitir que un modelo de lenguaje opere directamente sobre las cifras financieras introduce errores difíciles de detectar: redondeos inconsistentes, mezcla de ejercicios fiscales, fórmulas aplicadas de forma distinta entre ejecuciones o conclusiones convincentes sin soporte verificable. En software financiero, una sola cifra no reproducible destruye la confianza en toda la herramienta.

## Decisión

Establecer una **frontera estricta y unidireccional** entre la capa determinista y la capa probabilística:

1. **El código calcula:** toda normalización contable, ratio y métrica de valoración se ejecuta en Python con aritmética decimal exacta (`Decimal`) y funciones puras sin efectos secundarios, respaldadas por PostgreSQL para persistencia auditable.
2. **El modelo sintetiza:** el LLM queda restringido a tareas cualitativas (resumen de negocio, riesgos, noticias y propuesta inicial de comparables sujeta a confirmación humana).
3. **Flujo en una sola dirección:** ninguna salida de texto del LLM entra en una fórmula ni muta un objeto cuantitativo. Los prompts cualitativos reciben metadatos de identificación de la empresa (nombre, ticker, sector, país), nunca cifras calculadas del motor de valoración.
4. **Aislamiento de dependencias:** el paquete de valoración no puede importar ningún módulo de la capa de IA ni ningún SDK de proveedor LLM.

## Alternativas descartadas

- **Dejar que el LLM calcule ratios y valoración mediante prompts o *code interpreter* remoto:** más rápido para un prototipo, pero no garantiza reproducibilidad entre ejecuciones ni permite auditar cambios en el método de cálculo con control de versiones y tests unitarios.
- **Prescindir por completo de LLMs:** evita riesgos de alucinación, pero deja fuera el análisis de informes largos, riesgos cualitativos y eventos de sector que no aparecen en las tablas financieras.
- **Acoplar el cálculo y la capa de IA en un único servicio monolítico:** acelera la entrega inicial, pero difumina fronteras de responsabilidad y dificulta verificar con tests que el modelo nunca altera métricas financieras.

## Consecuencias y riesgos

- **Ventajas:** cada cifra es 100 % reproducible, testeable y versionable; cambiar de proveedor o modelo LLM solo afecta a un adaptador aislado; una caída de la capa de IA degrada únicamente la sección cualitativa sin romper la valoración.
- **Coste:** obliga a mantener contratos explícitos entre capas y a rechazar atajos donde sería cómodo pasar la ficha completa al prompt.
- **Riesgo residual:** si el análisis requiere juicio cualitativo que afecte a supuestos de valoración, la vía permitida son parámetros explícitos editables y confirmados por el usuario, nunca ajustes silenciosos escritos por el modelo.

## Criterios de verificación

- Un test de análisis estático (`ast`) verifica que el módulo cuantitativo no importa módulos de IA ni SDKs de LLM (ver [`tests/test_boundary.py`](../../tests/test_boundary.py)).
- Los snapshots cuantitativos son estructuras inmutables (`frozen=True`).
- Componer la ficha con o sin síntesis cualitativa produce métricas cuantitativas bit a bit idénticas.
