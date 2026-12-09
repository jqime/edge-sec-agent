# Resumen ejecutivo

Edge Security Agent permite a un operador comprobar la salud de una Orange Pi,
consultar actividad de seguridad y conservar su historial. El informe local
funciona sin un servicio de IA. Cowrie, las notificaciones y el análisis con
Ollama se configuran por separado.

| Pregunta operativa | Evidencia disponible |
|---|---|
| ¿Responde el proceso? | El watchdog consulta `/livez`. |
| ¿Está disponible el historial? | `/readyz` comprueba SQLite. La salud global añade recursos y dependencias. |
| ¿Qué se puede recuperar? | Las copias del agente contienen la base y los informes existentes. Configuración, secretos e índice RAG requieren copias separadas. |
| ¿Qué versión está sirviendo? | Contrasta el checkout en `/opt/edge-sec-agent/app/current`, el directorio de trabajo de la unidad y la revisión del canal `stable`. |

Los resultados fechados, el commit probado y las comprobaciones pendientes
figuran en el [registro de la instalación de referencia](../README.md#reference-deployment).
Para evaluar una instalación distinta, repite las sondas y comprueba la última copia.
Una medición de disponibilidad continua y un ensayo de recuperación tras pérdida
de alimentación requieren evidencia independiente.

[Operación](OPERATIONS.md) · [Recuperación](RECOVERY_RUNBOOK.md) · [Política de seguridad](../SECURITY.md)
