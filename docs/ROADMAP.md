# Roadmap de Mejoras — Edge Security Agent

Las prioridades operativas parten de la [comprobación en hardware](../README.md#reference-deployment). Queda pendiente reunir 24 horas continuas de muestras con los huecos y reinicios identificados, y ensayar en un sistema desechable la recuperación ante pérdida de alimentación. Para validar las integraciones al desplegar, registra por separado una entrega real de Telegram y una consulta completa al RAG.

Las siguientes propuestas se agrupan por área. Las prioridades alta, media y baja se representan mediante 🔴, 🟡 y 🟢.

## 1. Higiene del repositorio
| # | Tarea | Prioridad | Notas |
|---|---|---|---|
| P1.1 | Purga de bloat: `picoclaw_aarch64.deb` (~20 MB) del histórico | 🟢 | No es secreto; reduciría `.git` de 21M a ~2M. Requiere `filter-repo` + `--force`. |
| P1.2 | Limpiar "runs fantasma" de Actions (SHA pre-purga) | 🟢 | Solo estético; se autopurgan con el tiempo o vía API/soporte. |

## 2. Seguridad
| # | Tarea | Prioridad | Notas |
|---|---|---|---|
| P2.1 | Rotar `SECRET_KEY` (placeholder en `secrets.env`) | 🟡 | No usado hoy para sesiones; dejado consistente. |
| P2.2 | Alertas proactivas (Telegram) ante umbrales (temp, RAM, score) | 🟡 | Cadena `mcp_tools → legacy/scripts/telegram-notify.sh`. |
| P2.3 | Verificación de integridad periódica de `history.db` | 🟢 | `backup.timer` ya verifica al respaldar. |
| P2.4 | Firma/verificación de artefactos de release (SBOM) | 🟢 | Supply chain. |

## 3. Calidad y pruebas
| # | Tarea | Prioridad | Notas |
|---|---|---|---|
| P3.1 | Cubrir rutas críticas de fallo | 🟡 | Elegir los casos según impacto y cobertura medida en la revisión actual. |
| P3.2 | Ampliar tests de integración en CI | 🟡 | Hoy solo `test_chat_integration_runs_real_agent`. |
| P3.3 | Test de contrato contra `docs/api_spec.yaml` | 🟢 | Validar que los endpoints cumplen el esquema. |
| P3.4 | Rehabilitar/limpiar herramientas de `legacy/` o eliminarlas | 🟢 | Decidir soporte o retirada definitiva. |

## 4. Operación y observabilidad
| # | Tarea | Prioridad | Notas |
|---|---|---|---|
| P4.1 | Dashboards/alertas Prometheus (Grafana en nodo auxiliar) | 🟡 | `/metrics` ya expone score, temp, RAM, ssh_failures. |
| P4.2 | `update.timer` opt-in: validar flujo de rollback en staging | 🟢 | Ejercitar `update_safe.sh` end-to-end. |
| P4.3 | Notas de capacidad (RAM/térmico) para cargas LLM mayores | 🟢 | Registrar el modelo, la memoria y la carga de cada ensayo. |

## 5. Plataforma (largo plazo)
| # | Tarea | Prioridad | Notas |
|---|---|---|---|
| P5.1 | HA multi-nodo (agregación de métricas) | 🟢 | Fuera del alcance mono-nodo actual. |
| P5.2 | Análisis/anomalías con modelo local propio | 🟢 | Depende de capacidad del hardware. |
| P5.3 | Endurecimiento adicional: SELinux/AppArmor perfil dedicado | 🟢 | systemd ya aplica `ProtectSystem=strict`. |

## Criterio de aceptación por tarea
- Cambios de código: `pytest`, `ruff`, `mypy`, `compileall`, `bash -n` en verde.
- Cambios de CI/infra: workflow verde en **ambas** arquitecturas.
- Reescrituras de historia / firewall / systemd: backup previo en `/var/backups/edge-sec-agent/` + aprobación del owner.
