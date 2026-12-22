# Continuidad · 22 diciembre 2026

El punto de partida fue main `4e80d36` y stable `59de064`, árbol `6817a1c`. CI de ambos correcta. Consulta el [historial de acciones](https://github.com/jqime/edge-sec-agent/actions) para identificar la revisión posterior. El paquete de desarrollo 1.5.0.dev0 requiere migración de permisos y un índice Cowrie nuevo. La observación de 1.4.2 queda separada de esta rama.

El 22 de diciembre cambió el arranque observado y se detectó un hueco superior a nueve horas entre muestras. El reloj civil y el tiempo monotónico difieren. No hay evidencia continua de 24 h. Investigar la sincronización de hora y conservar la observación sin intervenir en el nodo.

1. Revalidar la misma revisión y arranque tras 24 h. Guardar identificadores, horas UTC, tiempos monotónicos, reinicios, errores, gaps de muestras, estado de timers y comprobantes de copias fuera de Git. Una lectura puntual no prueba disponibilidad continua.
2. Ensayar la [migración](OPERATIONS.md#integridad-de-la-instalación) en otro host. Revisar propiedad de todos los padres, configuración y tareas privilegiadas. Comparar contenido de la restauración, permisos efectivos, versión, sondas y rollback.
3. Elegir el SHA de main con CI completa y comprobar su árbol contra el candidato ensayado. Proponer un PR de promoción independiente. Verificar de nuevo CI en stable y ensayar el SHA resultante antes de autorizar una ventana. No reutilizar tags.
4. Pendientes de medición en placa aislada quedan la latencia del verificador, el coste del índice al crecer y la evaluación de embeddings reales. La evidencia de octubre y diciembre anterior está en [arquitectura](ARCHITECTURE.md) y [RAG](RAG.md).
