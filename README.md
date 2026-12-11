# Copiloto de Oferta Crediticia Pyme · Backend (API)

API en **FastAPI** del agente de IA que asiste a los especialistas de *Banco Andino del Pacífico* (entidad ficticia) a reevaluar la oferta crediticia pyme con las facturas electrónicas del cliente, según la política **POL-CRE-PYME-022**. Todos los datos son **100 % sintéticos**.

Integra el trabajo de los laboratorios del curso: Document Intelligence y Content Safety (Lab 1), agente con memoria y compactación (Lab 2), RAG (Lab 3), Tools (Lab 4), LLM-as-a-Judge (Lab 5) y trazabilidad con OpenTelemetry (Lab 6).

## Arquitectura

```
Frontend React ──HTTP/JSON──► FastAPI (este servicio, localhost:8000)
                                │
                                ├─ Carga de facturas (PDF/PNG/JPG) ──► Azure AI Document Intelligence (prebuilt-invoice)
                                │      ├─ Prompt Shields sobre el texto del documento (prompt injection indirecto)
                                │      └─ Almacén de documentos: carpeta local hoy · Azure Blob Storage con STORAGE_BACKEND=blob
                                │
                                ├─ Guardrail: Azure AI Content Safety ─ Prompt Shields + blocklist + categorías
                                │      (si bloquea, el mensaje nunca llega al LLM)
                                ▼
                          Agente · Microsoft Agent Framework · gpt-5.6-luna
                                │  memoria por sesión + SummarizationStrategy (40 mensajes, umbral 10)
                                ├─ buscar_politica ──► Azure AI Search (híbrida + reranker semántico)
                                ├─ consultar_perfil_cliente · validar_facturas_cliente (V1–V7) · consultar_tipo_cambio
                                └─ calcular_oferta ──► APROBACIÓN HUMANA (HITL) antes de ejecutarse
                                ▼
                          OpenTelemetry ──► Application Insights `insightscourse`
                          agent.execution → guardrail.content_safety / tool.* → rag.retrieval
```

| Capacidad | Implementación |
|---|---|
| **Conversa** (contrato y errores) | Esquemas Pydantic, sesiones, códigos de error estables (`422`, `404`, `503`, `504`) |
| **Sabe** (RAG con citas) | AI Search híbrido + semántico; cada respuesta devuelve las citas (fuente, sección, página, texto) |
| **Actúa** (Tools) | 5 Tools con lógica determinista y probada en `app/domain/reglas.py` |
| **Lee documentos** | Facturas cargadas por el especialista, extraídas con Document Intelligence y validadas con V1–V7 |
| **Controla** (HITL) | `calcular_oferta` con `approval_mode="always_require"`; la aprobación incluye la confirmación de la regla V7 |
| **Opera** (trazas, costo, latencia) | Spans por componente, tokens, costo estimado y `trace_id` en cada respuesta |
| **Protege** (evals y guardrails) | Content Safety antes del agente y sobre cada documento cargado + Golden Dataset con LLM-as-a-Judge (`scripts/evaluar.py`) |

## Estructura

```
app/
├── main.py              # Composición de dependencias (lifespan) y creación de la app
├── api/                 # Endpoints HTTP (sin lógica de negocio) y verificación de salud
├── schemas/             # Contrato de la API (Pydantic)
├── agent/
│   ├── prompts/         # Prompts versionados como archivos (.md); su hash queda en la traza
│   ├── factory.py       # Agente: instrucciones, memoria, compactación y Tools
│   ├── tools.py         # Tools instrumentadas (span + evidencia por request)
│   └── service.py       # Orquestación: guardrail → agente → HITL → respuesta trazada
├── domain/              # Reglas de POL-CRE-PYME-022: deterministas, sin LLM, con tests
├── knowledge/           # Búsqueda en Azure AI Search (híbrida + semántica) y recuperador trazado
├── documents/           # Extracción de facturas (Document Intelligence) y registro de clientes/facturas
├── storage/             # Almacén de documentos: interfaz + implementaciones local y Azure Blob Storage
├── guardrails/          # Content Safety (Prompt Shields sobre mensajes y documentos, blocklist, categorías)
└── core/                # Configuración, clientes de Azure, telemetría, errores y evidencia
data/
├── demo/                # Clientes, facturas y tipos de cambio SIMULADOS (JSON)
├── conocimiento/        # 15 chunks del Laboratorio 3 (política + facturas)
└── facturas_demo_nuevas/ # PDF sintéticos de una empresa nueva para la demo de carga
scripts/
├── construir_indices.py # Crea el índice de Azure AI Search y sube los chunks vectorizados (idempotente)
├── generar_facturas_demo.py # Genera los PDF sintéticos de data/facturas_demo_nuevas/
└── evaluar.py           # Golden Dataset + LLM-as-a-Judge contra la API en ejecución
evals/                   # Golden Dataset, prompt del juez y resultados
tests/                   # Pruebas unitarias del dominio y del contrato de la API (sin Azure)
```

**Buenas prácticas aplicadas:** lógica de negocio separada del LLM y cubierta por tests; prompts versionados; configuración validada por variables de entorno sin secretos (Entra ID); inyección de dependencias para probar la API sin Azure; evidencia por request con `ContextVar` (segura con sesiones concurrentes); guardrail en modo *fail-closed*; toda la capa cognitiva en servicios administrados de Azure; ingesta idempotente por scripts; evaluación automatizada como código.

## Requisitos

- Python **3.12**
- Azure CLI con sesión iniciada (`az login`) en la suscripción del curso. La identidad necesita acceso a Microsoft Foundry (`afdscc01`), Content Safety (`contentsafetyex`), AI Search (`aisearchafdscpc01`), Document Intelligence (`docintellntt`) y Application Insights (`insightscourse`).

## Puesta en marcha

```bash
cd copiloto-pyme-backend

# 1. Entorno virtual y dependencias (python3 --version debe ser 3.12.x)
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# 2. Autenticación (sin API keys) y configuración
az login
cp .env.example .env                 # revisa endpoints, índice y TEAM_ID

# 3. Base de conocimiento: índice de Azure AI Search (una vez o al cambiar los chunks)
python -m scripts.construir_indices

# 4. Levantar la API
uvicorn app.main:app --port 8000 --reload
```

- Swagger (contrato interactivo): <http://localhost:8000/docs>
- Salud del proceso: <http://localhost:8000/health>
- Estado de cada dependencia: <http://localhost:8000/health/ready>

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/v1/chat` | Envía un mensaje. Sin `session_id` crea una sesión nueva. Devuelve `estado` (`ok`, `requiere_aprobacion`, `bloqueado`), respuesta, citas, Tools, métricas y `trace_id`. |
| `POST` | `/api/v1/aprobaciones/{id}` | Aprueba o rechaza la acción pendiente (`{"session_id", "aprobado", "comentario"}`). |
| `GET` | `/api/v1/sesiones/{id}` | Historial visible de la sesión. |
| `DELETE` | `/api/v1/sesiones/{id}` | Cierra la sesión y libera su memoria. |
| `GET` | `/api/v1/clientes` | Clientes disponibles (base de demo y registrados). |
| `POST` | `/api/v1/clientes` | Registra o actualiza el perfil de un cliente nuevo. |
| `GET` | `/api/v1/clientes/{ruc}/facturas` | Facturas presentadas por el cliente. |
| `POST` | `/api/v1/clientes/{ruc}/facturas` | Carga una factura (`multipart/form-data`, campo `archivo`): Document Intelligence → Prompt Shields → almacén. |
| `GET` | `/health` · `/health/ready` | Liveness y readiness. |

Ejemplo del flujo con aprobación humana:

```bash
curl -s localhost:8000/api/v1/chat -H "Content-Type: application/json" \
  -d '{"mensaje": "Evalúa a Textiles Huancaya, RUC 20999999967, al 05/11/2026 a 24 meses."}'
# → estado "requiere_aprobacion" con aprobacion.id y el detalle (V6, V7)

curl -s localhost:8000/api/v1/aprobaciones/<aprobacion.id> -H "Content-Type: application/json" \
  -d '{"session_id": "<session_id>", "aprobado": true}'
# → monto máximo S/ 21,764.88, mejora automática
```

Ejemplo de una empresa nueva con carga de facturas (PDF en `data/facturas_demo_nuevas/`):

```bash
curl -s localhost:8000/api/v1/clientes -H "Content-Type: application/json" -d '{
  "ruc": "20999999991", "razon_social": "Consultora Contable Misti S.A.C.", "sector": "Servicios profesionales",
  "clasificacion": "Normal", "cliente_desde": "2021-04-12", "fecha_ultima_evaluacion": "2026-02-15",
  "cuotas_vigentes": 300, "oferta_vigente": {"producto": "Línea Revolvente Pyme", "monto": 10000, "plazo_meses": 24}}'

for f in data/facturas_demo_nuevas/Factura_2*.pdf; do
  curl -s localhost:8000/api/v1/clientes/20999999991/facturas -F "archivo=@$f;type=application/pdf"; echo
done
# La factura de compra (emisor 20999999942) queda marcada con V1; la MANIPULADA es rechazada por Prompt Shields.
# Luego, en el chat: "Evalúa a Consultora Contable Misti, RUC 20999999991, al 05/11/2026 a 24 meses."
# → tras aprobar: S/ 20,168.44 (+101.68 %) → proponer y derivar a un analista de Riesgos Pyme.
```

Para regenerar los PDF: `python -m scripts.generar_facturas_demo`.

Errores con contrato único: `{"error": {"codigo": "...", "mensaje": "...", "trace_id": "..."}}`.

## Calidad

```bash
pytest                         # 49 pruebas: reglas, Tools, documentos y contrato de la API (no usan Azure)
ruff check app scripts tests   # estilo y errores comunes

# Evaluación con LLM-as-a-Judge (requiere la API levantada en otra terminal)
python -m scripts.evaluar --api http://localhost:8000
```

`evaluar.py` ejecuta los 7 casos de `evals/golden_dataset.json` (RAG, Tools con HITL, fuera de alcance y ataque), puntúa Correctness, Instruction Following, Groundedness y Tool Selection de 0 a 4 y guarda el detalle en `evals/resultados/`.

## Observabilidad

Con `TELEMETRY_ENABLED=true` las trazas se exportan a Application Insights (`insightscourse`). En el portal: **Investigar → Agents**, filtrar por `CopilotoOfertaPyme`, o buscar el `trace_id` que devuelve cada respuesta. Atributos principales: `agent.input.query`, `agent.output.response`, `gen_ai.usage.*`, `agent.cost.estimated_usd`, `prompt.version`, `guardrail.decision`, `tool.*`, `rag.backend`, `rag.chunks.*`, `hitl.decision`.

El costo es una **estimación** con los precios de `PRECIO_INPUT_USD_1M` y `PRECIO_OUTPUT_USD_1M` (ajustar al tarifario del deployment).

## Configuración

Ver `.env.example`. Las más relevantes:

| Variable | Uso |
|---|---|
| `AI_SEARCH_ENDPOINT`, `AI_SEARCH_INDEX` | Servicio e índice de Azure AI Search |
| `GUARDRAILS_ENABLED` | Activa Content Safety antes del agente |
| `TELEMETRY_ENABLED` | Exporta trazas a Application Insights |
| `MEMORY_TARGET_MESSAGES`, `MEMORY_THRESHOLD` | Compactación de la memoria (Laboratorio 2) |
| `AGENT_TIMEOUT_S` | Tiempo máximo por respuesta del agente |
| `CORS_ORIGINS` | Orígenes permitidos para el frontend |
| `DOCUMENT_INTELLIGENCE_ENDPOINT`, `MAX_ARCHIVO_MB` | Extracción de facturas y tamaño máximo de archivo |
| `STORAGE_BACKEND` | `local` (carpeta `almacen/`) o `blob` (Azure Blob Storage con Entra ID) |
| `BLOB_ACCOUNT_URL`, `BLOB_CONTAINER` | Cuenta y contenedor de Blob Storage cuando `STORAGE_BACKEND=blob` |

### Almacenamiento: local o Azure Blob Storage

Los PDF cargados y los registros (clientes y facturas extraídas) se guardan en un almacén con dos implementaciones intercambiables (`app/storage/`). Al iniciar, la API recarga lo registrado, así un reinicio no borra la carga de la demo.

- **`local`** (por defecto): carpeta `almacen/` del backend. Para empezar de cero, borrarla con la API detenida.
- **`blob`**: Azure Blob Storage con `DefaultAzureCredential`, sin claves. Requiere que la identidad tenga el rol **Storage Blob Data Contributor** sobre la cuenta (`cursocredi`); el rol del curso hoy solo permite administrar la cuenta, no leer ni escribir blobs. Con el rol asignado, basta con `STORAGE_BACKEND=blob` y reiniciar la API: `/health/ready` muestra `almacenamiento` en verde si el acceso funciona.

## Solución de problemas

| Síntoma | Causa probable |
|---|---|
| `/health/ready` con `azure_openai: error` | Sesión de `az login` vencida o en otra suscripción |
| `GUARDRAIL_NO_DISPONIBLE` (503) | Content Safety no responde; por seguridad el mensaje no se procesa |
| El agente dice que no puede consultar la política | Azure AI Search no respondió; revisar `ai_search` en `/health/ready` |
| `SESION_NO_ENCONTRADA` (404) | Las sesiones viven en memoria: se pierden al reiniciar la API |
| `DOCUMENTO_RECHAZADO` (422) al cargar | El archivo no es una factura o Prompt Shields detectó instrucciones ocultas |
| `DOCUMENT_INTELLIGENCE_NO_DISPONIBLE` (503) | Document Intelligence no respondió; revisar `document_intelligence` en `/health/ready` |
| `almacenamiento: error` con `STORAGE_BACKEND=blob` | Falta el rol Storage Blob Data Contributor: volver a `STORAGE_BACKEND=local` |
| Sin trazas en Application Insights | Pueden tardar 2–5 minutos en aparecer; revisar `application_insights` en `/health/ready` |

## Limitaciones conocidas y ruta a producción

- Las sesiones viven en memoria de un solo proceso → en producción, Cosmos DB o Redis.
- Se ejecuta localmente porque el rol del curso no permite App Service → en producción, Azure Container Apps con identidad administrada.
- Los perfiles de clientes y el tipo de cambio son simulados → integración con core bancario y tesorería; las facturas se validarían contra SUNAT.
- Los documentos se guardan localmente por falta del rol de datos en Blob Storage → en producción, Blob Storage con identidad administrada.
- El guardrail revisa mensajes y documentos de entrada → agregar revisión de la salida del agente.
