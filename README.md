# INEI MCP: datos abiertos del INEI (Perú) para asistentes de IA y la terminal

<!-- mcp-name: io.github.JOSETRA44/inei-mcp -->

[![CI](https://github.com/JOSETRA44/INEI-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/JOSETRA44/INEI-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org)

**inei-mcp** es un servidor MCP (Model Context Protocol) y una herramienta de línea de
comandos, escritos en Python, que consultan **INEI Estadist**, la plataforma de datos
abiertos del [Instituto Nacional de Estadística e Informática (INEI)](https://www.inei.gob.pe/)
del Perú. Trabaja con tres tipos de datos:

- **Censo 2017** (Censos Nacionales 2017: XII de Población y VII de Vivienda): perfil de
  población por departamento y tableros nacionales demográfico y social.
- **Indicadores estadísticos**: búsqueda por palabra clave, sin importar tildes, en el
  catálogo temático del INEI.
- **Ubigeo**: los 25 departamentos del Perú con su código de ubigeo, su código de
  departamento (`ccdd`) y su identificador de geografía (`id_geografia`).

Está pensado para quien quiere consultar estadísticas del Perú desde un asistente de IA
compatible con MCP (Claude Desktop, Claude Code, Cursor, VS Code u otro cliente MCP por
stdio) o desde la terminal, y exportarlas a CSV, JSON, JSONL o Markdown. No necesita
clave de API ni cuenta.

**Autor:** José Gabriel Huanaco Muñoz ([@JOSETRA44](https://github.com/JOSETRA44)),
estudiante de Economía en la Universidad Nacional de San Agustín de Arequipa (UNSA).

> **In English:** inei-mcp is an MCP server and command-line tool for open data from
> Peru's national statistics institute (INEI): Census 2017 population profiles, the
> statistical indicator catalog and department ubigeo codes. No API key needed.

Es un proyecto independiente: no es un producto oficial del INEI.

## Estado del servicio del INEI

El 11 de diciembre de 2026 la API pública `https://estadistapi.inei.gob.pe/api/v1`
respondía `404` en todas sus rutas y `https://estadist.inei.gob.pe` mostraba
«Sistema de Información Distrital en mantenimiento». Mientras siga así, las herramientas
no devuelven datos: responden con un error que dice que el servicio no está disponible
(código `not_found`, código de salida 3 en la CLI) y no culpan al identificador consultado.
Si el INEI publica la API en otra dirección, la variable `INEI_BASE_URL` permite apuntar
a ella sin cambiar el código.

## Qué hace y qué no

- La API del INEI solo ofrece geografía **a nivel de departamento**. Las herramientas de
  provincias y distritos existen, pero devuelven datos departamentales y lo indican en
  la respuesta.
- `inei_get_indicator_data` (y `inei indicators data`) devuelve el perfil censal completo
  de la geografía pedida, no el valor de un único indicador: los endpoints de indicador
  individual de la API no están disponibles.
- Las respuestas correctas se guardan en caché: 30 días para el Censo 2017 y los
  departamentos (datos que no cambian) y 6 horas para los indicadores. Los errores nunca
  se guardan.

## Instalación

Requisitos: Python 3.11 o superior y [uv](https://docs.astral.sh/uv/).

Instalar los comandos `inei` e `inei-mcp` desde PyPI:

```bash
uv tool install inei-mcp
```

Para usar el servidor MCP no hace falta instalar nada: los clientes de la sección
siguiente lo lanzan con `uvx inei-mcp`.

Para probar el código más reciente, o trabajar desde el código fuente:

```bash
uv tool install git+https://github.com/JOSETRA44/INEI-mcp   # última versión de GitHub

git clone https://github.com/JOSETRA44/INEI-mcp.git
cd INEI-mcp
uv sync
uv run inei --help      # línea de comandos
uv run inei-mcp         # servidor MCP por stdio
```

## Uso con un cliente MCP

Claude Desktop (`claude_desktop_config.json`) u otro cliente que use el mismo formato:

```json
{
  "mcpServers": {
    "inei": {
      "command": "uvx",
      "args": ["inei-mcp"]
    }
  }
}
```

Claude Code:

```bash
claude mcp add inei -- uvx inei-mcp
```

Desde un clon local (para desarrollo), cambia la ruta por la de tu copia:

```json
{
  "mcpServers": {
    "inei": {
      "command": "uv",
      "args": ["--directory", "/ruta/a/INEI-mcp", "run", "inei-mcp"]
    }
  }
}
```

### Herramientas (9)

| Herramienta | Qué hace |
|-------------|----------|
| `inei_get_departments` | Lista los 25 departamentos con `id_geografia`, ubigeo y `ccdd` |
| `inei_get_provinces` | Busca un departamento por su `ccdd` (la API no tiene provincias) |
| `inei_get_districts` | Lista o filtra por nombre; hoy devuelve departamentos (la API no tiene distritos) |
| `inei_search_indicators` | Busca indicadores estadísticos por palabra clave |
| `inei_get_indicator_data` | Perfil censal de una geografía, junto con el indicador pedido |
| `inei_browse_topics` | Recorre el árbol temático de indicadores |
| `inei_get_geography_profile` | Perfil de población del Censo 2017 de un departamento |
| `inei_get_census_dashboard` | Tablero nacional del Censo 2017: demográfico o social |
| `inei_get_data_sources` | Fuentes oficiales de datos de la plataforma |

### Prompts (3)

| Prompt | Qué hace |
|--------|----------|
| `demographic_analysis` | Guía para analizar la población de un departamento |
| `regional_comparison` | Compara un indicador entre regiones del Perú |
| `census_deep_dive` | Análisis amplio del Censo 2017: demografía, indicadores sociales y vivienda |

### Recursos (3)

| URI | Contenido |
|-----|-----------|
| `inei://api-guide` | Guía de la API de INEI Estadist |
| `inei://department-codes` | Códigos e identificadores de los 25 departamentos |
| `inei://thematic-categories` | Categorías de indicadores con identificadores de ejemplo |

## Línea de comandos `inei`

La CLI usa el mismo cliente y la misma lógica que el servidor MCP.

```bash
inei ubigeo departments                          # tabla en la terminal
inei ubigeo departments -f csv -o departamentos.csv
inei indicators search "agua potable" -f json
inei indicators search poblacion --all --max 500 -f jsonl
inei census profile --id-geografia 2150000       # Lima
inei census dashboard --tipo social
inei describe --json                             # todos los comandos y opciones
inei cache stats                                 # también: inei cache path / clear
inei mcp                                         # arranca el servidor MCP
```

Formatos de salida (`-f`): `table` (por defecto), `json`, `jsonl`, `csv` y `md`.
Opciones globales: `-o ARCHIVO`, `-q` (sin mensajes en stderr), `--no-color`,
`--refresh` (ignora la caché y vuelve a pedir) y `--no-cache`.

Con `-f json` la salida es un sobre con `ok`, `command`, `source`, `fetched_at`, `cached`,
`count`, `meta`, `data` y `rows`; si falla, trae `ok: false` y `error.code`,
`error.message` y `error.hint`. Códigos de salida:

| Código | `error.code` | Significado |
|--------|--------------|-------------|
| 0 | | Correcto |
| 1 | `api`, `internal` | Respuesta inesperada de la API o error interno |
| 2 | `usage` | Opción o argumento inválido |
| 3 | `not_found` | Identificador inexistente o servicio del INEI no disponible |
| 4 | `auth` | La petición fue rechazada (401/403), normalmente por un proxy |
| 5 | `rate_limit` | Demasiadas peticiones (429) |
| 6 | `network` | Sin conexión, tiempo agotado o configuración de red/proxy inválida |

## Configuración

Todas las variables son opcionales; los valores de [.env.example](.env.example) son los
predeterminados.

| Variable | Predeterminado | Uso |
|----------|----------------|-----|
| `INEI_BASE_URL` | `https://estadistapi.inei.gob.pe/api/v1` | Dirección de la API |
| `INEI_TIMEOUT` | `30` | Tiempo máximo por petición, en segundos |
| `INEI_MAX_RETRIES` | `2` | Reintentos ante HTTP 429/500/503 (0 a 5) |
| `INEI_CACHE_TTL` | `21600` | Caché de indicadores, en segundos (0 la desactiva) |
| `INEI_CACHE_TTL_CENSUS` | `2592000` | Caché del Censo 2017 y los departamentos, en segundos |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR` |
| `INEI_CACHE_DIR` | carpeta de caché del usuario | Solo la CLI: dónde guarda su caché en disco |

El servidor MCP guarda la caché en memoria; la CLI, en disco.

## Desarrollo

```bash
uv sync                 # instala dependencias exactas desde uv.lock
uv run pytest           # tests (no usan la red: la API se simula)
uv run ruff check .     # lint
uv run mypy             # tipos
```

La integración continua ([.github/workflows/ci.yml](.github/workflows/ci.yml)) corre en
cada push y pull request: tests, ruff y mypy en Python 3.11, 3.12 y 3.13 (Linux) y 3.12
(Windows); además construye el paquete, lo instala en un entorno vacío, arranca el
servidor MCP y valida `server.json` contra su esquema.

`formato.json` es la especificación Swagger 2.0 de la API de INEI Estadist, guardada como
referencia.

## Fuente de los datos

Todos los datos vienen de **INEI Estadist**, del Instituto Nacional de Estadística e
Informática del Perú. Fuente principal: Censos Nacionales 2017, XII de Población y VII de
Vivienda. Cita al INEI cuando uses estos datos.

## Licencia

[MIT](LICENSE). © 2026 José Gabriel Huanaco Muñoz ([@JOSETRA44](https://github.com/JOSETRA44)).
