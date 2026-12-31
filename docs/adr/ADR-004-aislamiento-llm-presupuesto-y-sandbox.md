# ADR-004 — Aislamiento de la capa de IA, control de gasto y lectura en sandbox

- **Estado:** Aceptada
- **Ámbito:** Adaptador LLM (`ai`), control presupuestario (`budget`), lectura de informes oficiales

## Contexto

Integrar llamadas a modelos LLM en una aplicación real introduce tres riesgos operativos que no existen en el motor cuantitativo:

1. **Coste no acotado:** bucles de reintento, documentos extensos o cambios de modelo pueden disparar el gasto mensual sin aviso.
2. **Acoplamiento al proveedor:** depender de un SDK o modelo concreto repartido por el código encarece cualquier migración o prueba comparativa entre tiers de modelo (por ejemplo, equilibrar coste y calidad entre modelos ligeros y modelos de frontera).
3. **Inyección de prompts y exfiltración en lectura de documentos:** al procesar informes oficiales externos (PDF de cientos de páginas), un documento malicioso o mal parseado podría contener instrucciones incrustadas si el modelo dispone a la vez de acceso a ficheros locales y salida a red.

## Decisión

1. **Aislamiento en un único adaptador con esquema estructurado:** todas las llamadas al proveedor LLM viven en un único módulo, con versión fijada del SDK y salida estructurada validada contra contrato.
2. **Control de presupuesto *fail-closed* en aplicación:** además del límite de facturación del proveedor, la aplicación registra cada invocación (incluidas las fallidas) con tokens y coste estimado. Antes de ejecutar una llamada, comprueba de forma atómica que:

   ```text
   gasto_acumulado_mes + coste_peor_caso_llamada <= tope_mensual
   ```

   Si se supera el tope, la llamada se rechaza localmente antes de salir a red y el resto de la ficha sigue funcionando con normalidad.
3. **Separación de privilegios en 4 pasos para lectura de informes largos:** el modelo nunca tiene acceso simultáneo a internet y al sistema de ficheros:

   ```text
   1. Búsqueda       (solo buscador web, sin ficheros)         ──► URLs candidatas de informes
   2. Descarga       (código determinista: HTTPS, allowlist,   ──► texto plano en directorio temporal
                      límites de tamaño/tiempo, sin red local)
   3. Lectura        (modelo en sandbox restringido, solo       ──► extracción con cita y página
                      lectura sobre la carpeta temporal, sin red)
   4. Validación     (código determinista: citas y cuadres)     ──► persiste o descarta completo
   ```

4. **Ejecución explícita bajo demanda:** la lectura profunda no corre en segundo plano al abrir la app ni por temporizadores ocultos; solo se dispara bajo petición explícita y con concurrencia acotada.

## Alternativas descartadas

- **Confiar únicamente en el límite mensual de la consola del proveedor:** no permite mostrar consumo dentro de la app ni cortar preventivamente antes de emitir la petición.
- **Permitir que el mismo agente descargue PDFs y lea ficheros locales en una sola sesión:** combina entrada no confiable con salida de red y abre superficie a exfiltración por *prompt injection*.
- **Enviar el informe anual completo en un único prompt sin filtrado ni partición:** dispara el consumo de tokens y empeora la precisión de las citas.

## Consecuencias y riesgos

- **Ventajas:** coste predecible y auditable; superficie de seguridad mínima al leer PDFs externos; cualquier fallo del proveedor o agotamiento de presupuesto degrada con gracia sin afectar al núcleo financiero.
- **Coste:** añade complejidad operativa (registro de uso, directorio temporal efímero, validación en múltiples pasos) frente a una llamada directa al SDK.
- **Qué obligaría a revisar esta decisión:** cambios en las políticas de sandbox de las herramientas utilizadas, cambios sustanciales en el precio por token o una tasa de rechazo de extracción que haga inviable el flujo de lectura.

## Criterios de verificación

- **Verificado en este repositorio ([`tests/test_grounding_and_budget.py`](../../tests/test_grounding_and_budget.py)):**
  - `MonthlyBudgetGuard` bloquea la llamada antes de invocar al adaptador LLM cuando el gasto comprometido del mes más el peor caso supera el tope, y rechaza valores `NaN`/`Infinity` en *fail-closed*.
  - Un test multihilo verifica que la reserva previa bajo `threading.Lock` impide superar el tope ante llamadas concurrentes (sin condición de carrera TOCTOU).
  - Cada intento (exitoso o fallido) queda registrado en el libro de gasto con mes y techos de tokens, y la ventana presupuestaria se reinicia al cambiar de mes.
- **Verificado en el repositorio privado:** candado transaccional sobre la tabla de uso en PostgreSQL y prueba de encierro del sandbox documental verificando rechazo de lectura fuera del directorio temporal y ausencia de herramientas de red o escritura.
