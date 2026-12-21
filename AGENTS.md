# Edge Security Agent

Trabaja desde un único clon por rama. Antes de editar, consulta [continuidad](docs/CONTINUITY.md), README, SECURITY, operaciones y el workflow. El historial anterior al cambio de formato sigue en Git (`git log -- AGENTS.md`). Evita copiar bitácoras privadas, identificadores del nodo o secretos al repositorio.

En casa y en clase usa un clon Linux en un sistema de archivos nativo de WSL2 o Linux para conservar modos y LF. Comprueba `git status -sb`, `git fetch origin`, `git log -1 --format="%H %T"` y `gh run list -L 5`. Conserva trabajo local. Parte de origin/main en una rama nueva.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt sqlite-vec==0.1.9 ollama==0.6.5
pip check
ruff check src tests
mypy src --ignore-missing-imports
python -m pytest tests --cov=src
python -m pytest tests -m integration
git diff --check
```

Prueba [la demo](docs/presentation_guide.md) con datos sintéticos. Usa la matriz de CI para instalación, rollback, Bash y unidades. Revisa el diff, los ejecutables y el SHA de los dos runners antes de fusionar. Separa main, promoción a stable y despliegue. Ningún acceso de producción se presupone. Registra evidencias y bloqueos en el único registro de continuidad. Nunca ejecutes tareas privilegiadas desde un checkout modificable por el servicio.
