"""Configuración mínima para que las pruebas no dependan de un .env ni de Azure."""

import os

for clave, valor in {
    "FOUNDRY_MODEL_ENDPOINT": "https://ejemplo.openai.azure.com/openai/v1/",
    "CONTENT_SAFETY_ENDPOINT": "https://ejemplo.cognitiveservices.azure.com/",
    "AI_SEARCH_ENDPOINT": "https://ejemplo.search.windows.net",
    "DOCUMENT_INTELLIGENCE_ENDPOINT": "https://ejemplo.cognitiveservices.azure.com/",
    "TELEMETRY_ENABLED": "false",
}.items():
    os.environ.setdefault(clave, valor)
