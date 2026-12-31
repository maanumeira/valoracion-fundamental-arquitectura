# ADR-002 — Aislamiento de fuentes de datos y tests deterministas

- **Estado:** Aceptada
- **Ámbito:** Adaptadores de datos de mercado (`sources`), suite de tests (`tests`)

## Contexto

Los datos financieros externos (cotizaciones, estados financieros, resolución de identificadores ISIN a ticker) provienen de proveedores heterogéneos y con fallos frecuentes en el mundo real:

- Cambios silenciosos de esquema o formato en APIs públicas o librerías no oficiales.
- Diferencias de divisa, desfases trimestrales o resolución ambigua de tickers en bolsas secundarias.
- Límites de cuota o indisponibilidad temporal durante el desarrollo y la ejecución de tests.

Si las llamadas a proveedores externos se reparten por el backend o se ejecutan dentro de los tests automáticos, el sistema se vuelve frágil, lento y no determinista.

## Decisión

1. **Un único punto de contacto (puertos y adaptadores):** solo el módulo de fuentes conoce las librerías o APIs externas. El resto del sistema consume contratos internos normalizados definidos mediante protocolos (`Protocol`).
2. **Normalización y defensas en la frontera:** correcciones conocidas (resolución de bolsa principal, control de divisa, validación de fechas de resultados) viven encapsuladas en el adaptador antes de entregar datos al dominio.
3. **Degradación controlada:** si una fuente falla, la aplicación conserva y muestra el último snapshot persistido en PostgreSQL junto con su marca temporal, en lugar de vaciar la ficha.
4. **Tests 100 % deterministas sin red:** la suite automática nunca realiza llamadas de red, ni a proveedores financieros ni a modelos LLM, ni toca la base de datos de producción. Toda la verificación corre sobre fixtures grabados y adaptadores falsos en memoria. Las pruebas contra proveedores reales se reservan a chequeos de humo manuales separados.

## Alternativas descartadas

- **Integrar las librerías de mercado directamente en los endpoints y servicios de valoración:** reduce boilerplate inicial, pero convierte cualquier cambio de proveedor en una refactorización transversal.
- **Ejecutar tests de integración contra APIs reales en cada cambio:** introduce falsos rojos por caídas externas, variabilidad temporal de precios y latencia de segundos o minutos por ejecución.

## Consecuencias y riesgos

- **Ventajas:** la suite completa corre en milisegundos y con resultado idéntico en cualquier máquina; cambiar de proveedor financiero solo requiere implementar un nuevo adaptador conforme al protocolo.
- **Riesgo principal:** los fixtures grabados pueden quedarse desactualizados si un proveedor cambia su respuesta en producción.
- **Mitigación:** registrar los casos anómalos detectados en pruebas de humo manuales como nuevos fixtures de regresión en la suite determinista.

## Criterios de verificación

- **Verificado en este repositorio ([`tests/test_boundary.py`](../../tests/test_boundary.py), [`tests/test_grounding_and_budget.py`](../../tests/test_grounding_and_budget.py)):**
  - Un test `ast` garantiza que ninguno de los módulos de `contracts/` importa librerías de terceros ni clientes de red.
  - La orquestación punta a punta (`build_company_dossier`) corre sobre protocolos (`MarketDataPort`, `QualitativeLLMPort`) con adaptadores falsos en memoria y un fixture JSON grabado, sin internet ni credenciales.
- **Verificado en el repositorio privado:** un test de frontera adicional comprueba que solo el paquete de fuentes importa los clientes reales de datos de mercado, complementado con pruebas de humo manuales sobre una base de pruebas aislada.
