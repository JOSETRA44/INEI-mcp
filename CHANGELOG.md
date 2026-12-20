# Changelog

Los cambios relevantes del proyecto se documentan aquí.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el
proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [0.1.0]

Primera versión pública. Lo que incluye el paquete:

### Añadido

- Servidor MCP por stdio (`inei-mcp`) con 9 herramientas sobre la API pública de
  INEI Estadist: departamentos y códigos de ubigeo, búsqueda y navegación de
  indicadores estadísticos, perfil de población y tableros nacionales del Censo 2017 y
  fuentes de datos. Incluye 3 prompts de análisis y 3 recursos de referencia.
- Herramienta de línea de comandos (`inei`) que usa el mismo cliente y la misma lógica:
  salida en `table`, `json`, `jsonl`, `csv` y `md`; en JSON, un sobre estable que en caso
  de error incluye código y sugerencia; códigos de salida documentados; `describe --json`
  y caché en disco (`--refresh`, `--no-cache`, `inei cache stats|path|clear`).
- Caché de respuestas correctas (30 días para Censo 2017 y departamentos, 6 horas para
  indicadores); los errores nunca se guardan.
- Configuración opcional por variables de entorno (`INEI_BASE_URL`, `INEI_TIMEOUT`,
  `INEI_MAX_RETRIES`, `INEI_CACHE_TTL`, `INEI_CACHE_TTL_CENSUS`, `LOG_LEVEL`,
  `INEI_CACHE_DIR`).
- Si la API del INEI no está disponible, las herramientas lo indican con un error
  `not_found` (código de salida 3 en la CLI) en lugar de culpar al identificador
  consultado.
- Integración continua en GitHub Actions: ruff, mypy y pytest en Python 3.11–3.13 y
  Windows, construcción del paquete con prueba de arranque del servidor instalado y
  validación de `server.json` contra el esquema del registro MCP.
- Flujo de publicación (`release.yml`) disparado por tags `v*`, con PyPI por trusted
  publishing (OIDC) y registro MCP.

### Limitaciones conocidas

- La API del INEI solo ofrece geografía a nivel de departamento: las herramientas de
  provincias y distritos devuelven datos departamentales y lo indican.
- `inei_get_indicator_data` devuelve el perfil censal completo de la geografía pedida, no
  el valor de un único indicador.
