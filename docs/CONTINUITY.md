# Continuidad · 22 diciembre 2026

El [PR #45](https://github.com/jqime/edge-sec-agent/pull/45) dejó main en `f66bb92`. La preparación de 1.5.0 parte de ese commit. La referencia de producción observada es 1.4.2 (`59de064`). Consulta [Actions](https://github.com/jqime/edge-sec-agent/actions) para verificar el SHA posterior. Preparar una versión en main no cambia el nodo.

## Evidencia por perfil

- **Intermitente, 1.4.2.** Dos ventanas observadas en encendidos diferentes mostraron cadencia de 15 minutos con hasta 10 s adicionales. Solo se conserva el journal del último arranque. Se verificaron inicio automático, ajuste NTP, recuperación del colector de autenticación en el siguiente ciclo, sondas, muestreo y copias. El intervalo nocturno es compatible con un apagado previsto, sin confirmación de la causa. El acceso tras el arranque funcionó. Queda por observar una pérdida y recuperación de red en caliente.
- **Continuo.** Prueba de 24 horas no realizada. Sigue pendiente para acreditar 24/7. No bloquea el uso intermitente. Aplica los [criterios de operación](OPERATIONS.md#perfiles-de-funcionamiento) al SHA instalado.
- **Almacenamiento.** Un aviso de configuración MMC precedió a la inicialización de la tarjeta y al montaje en escritura. Sin errores de E/S ni de ext4 identificados en el arranque disponible. Vigilar recurrencia. La recuperación de WAL tras salida abrupta del escritor se ensaya en Linux aislado. No se ha probado un corte eléctrico en hardware.

## Antes de promover y desplegar

1. Confirmar CI de ambas arquitecturas y comparar el árbol probado con el de main. Proponer promoción independiente a stable. Verificar CI y ensayar el SHA resultante antes de desplegar o etiquetar.
2. Mantener el actualizador heredado desactivado. La [migración de permisos](OPERATIONS.md#integridad-de-la-instalación) se ensayó en ARM64 emulado con datos sintéticos. Falta aplicarla en hardware. Proteger las rutas de backup, watchdog, actualización y firewall, incluidas sus configuraciones. Conservar la variante instalada del colector, identificada en `51ab242`, tras revisión.
3. En una ventana con alimentación estable, refrescar la copia externa tras pausar escritores. Se verificó la restauración aislada de SQLite, informes y ajustes permitidos. Mantener fuera de Git las evidencias privadas y la custodia de credenciales. Confirmar recuperación del perfil de cifrado y acceso de contingencia. Preparar rollback desde fuentes verificadas sin reactivar rutas inseguras.
4. Tras la migración verificar permisos efectivos, sondas y primera muestra y copia. Observar el próximo encendido previsto. Quedan pendientes en placa la latencia del verificador, el crecimiento del índice Cowrie y embeddings reales. Para el esquema 2 usar un índice nuevo y conservar el anterior fuera de línea.
