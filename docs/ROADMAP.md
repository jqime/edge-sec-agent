# Prioridades y propuestas de Edge Security Agent

Esta página separa los resultados documentados de las tareas pendientes y
las ideas en estudio. Las prioridades proceden del backlog del proyecto.
El alcance operativo actual es un único nodo.

## Completado con alcance acotado

- [Instalación repetida y rollback en ARM64 emulado](ARCHITECTURE.md#evidencia-y-límites)
  con datos sintéticos y una respuesta HTTP 503 inducida.
- [Restauración por etapas](RECOVERY_RUNBOOK.md) con bloqueo cooperativo,
  pruebas de fallo y recuperación tras una interrupción de proceso.
- [CI en dos arquitecturas](OPERATIONS.md#integración-y-promoción) con una
  selección de integración para ejecutar el agente real en ARM64.

## En curso

- [Validación operativa y promoción independiente](CONTINUITY.md) de los cambios en permisos y análisis local.

## Validaciones pendientes

| Objetivo | Evidencia que falta |
|---|---|
| Uso intermitente | Confirmar en la versión instalada los [criterios por encendido](OPERATIONS.md#perfiles-de-funcionamiento) y documentar las desconexiones previstas. |
| Funcionamiento 24/7 | Prueba de 24 horas consecutivas no realizada. Pendiente para acreditar este perfil. |
| Recuperación tras pérdida de alimentación | Ensayo en un sistema desechable y cotejo de datos tras el arranque. |
| Actualización por temporizador | Ejecución programada en un entorno de ensayo con validación de la reversión. |
| Integraciones opcionales | Entrega real de Telegram y consulta completa con recuperación vectorial en la instalación evaluada. |

## Propuestas en estudio

| Área | Prioridad media | Prioridad baja |
|---|---|---|
| Seguridad | Revisar la rotación de secretos y alertas por temperatura, memoria y puntuación. | Comprobaciones adicionales de SQLite, firma de artefactos, inventario de componentes y perfil SELinux o AppArmor. |
| Calidad | Ampliar la integración y los casos de fallo según el riesgo observado. | Probar el contrato OpenAPI y revisar las utilidades de `legacy/`. |
| Operación | Paneles y alertas con Prometheus y Grafana. El recuento de fallos SSH está en `/api/metrics`. | Medir memoria y temperatura con modelos mayores. |
| Repositorio y plataforma | — | Revisar el tamaño del historial y ejecuciones antiguas. Explorar agregación entre nodos y análisis local de anomalías. |

Para cambios de código, consulta las [pruebas locales](../README.md#development-and-testing).
Para cambios de CI, revisa ambas arquitecturas. El backlog exige aprobación del
responsable y copia previa para cambios de historial, firewall o systemd.
