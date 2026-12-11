"""Contrato de clientes y facturas cargadas desde la interfaz."""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

RUC = r"^(10|20)\d{9}$"
Sector = Literal["Panadería y alimentos", "Textil y confección", "Comercio minorista", "Servicios profesionales", "Transporte"]
Clasificacion = Literal["Normal", "CPP", "Deficiente", "Dudoso", "Pérdida"]
Producto = Literal["Préstamo Capital de Trabajo Pyme", "Línea Revolvente Pyme"]


class OfertaVigente(BaseModel):
    producto: Producto
    monto: float = Field(..., gt=0, le=10_000_000)
    plazo_meses: Literal[6, 12, 18, 24, 36]


class ClienteRequest(BaseModel):
    """Perfil que exige la política y que no figura en las facturas (sección 2 y Paso 4)."""

    ruc: str = Field(..., pattern=RUC)
    razon_social: str = Field(..., min_length=3, max_length=150)
    sector: Sector
    clasificacion: Clasificacion
    cliente_desde: date
    fecha_ultima_evaluacion: date
    cuotas_vigentes: float = Field(..., ge=0, le=10_000_000)
    oferta_vigente: OfertaVigente
    ruc_relacionados: list[str] = Field(default_factory=list, description="RUC del mismo grupo económico (regla V5).")

    @model_validator(mode="after")
    def _coherencia(self):
        if self.fecha_ultima_evaluacion < self.cliente_desde:
            raise ValueError("La última evaluación no puede ser anterior a la fecha de alta del cliente.")
        if any(not re.fullmatch(RUC, r) for r in self.ruc_relacionados):
            raise ValueError("Los RUC relacionados deben tener 11 dígitos y empezar con 10 o 20.")
        return self

    model_config = {"json_schema_extra": {"examples": [{
        "ruc": "20999999991", "razon_social": "Consultora Contable Misti S.A.C.", "sector": "Servicios profesionales",
        "clasificacion": "Normal", "cliente_desde": "2021-04-12", "fecha_ultima_evaluacion": "2026-02-15",
        "cuotas_vigentes": 300.0,
        "oferta_vigente": {"producto": "Línea Revolvente Pyme", "monto": 10000.0, "plazo_meses": 24},
        "ruc_relacionados": [],
    }]}}


class ClienteResumen(BaseModel):
    ruc: str
    razon_social: str
    sector: str
    clasificacion: str
    cliente_desde: str
    fecha_ultima_evaluacion: str
    cuotas_vigentes: float
    oferta_vigente: OfertaVigente
    origen: Literal["demo", "registrado"]
    facturas: int


class FacturaCargada(BaseModel):
    numero: str | None
    emisor: str | None
    ruc_emisor: str | None
    cliente: str | None
    ruc_cliente: str | None
    fecha_emision: str | None
    moneda: str
    subtotal: float | None
    igv: float | None
    total: float | None
    items: int
    confianza: dict[str, float]
    campos_baja_confianza: list[str]
    observaciones: list[str] = Field(description="Alertas preliminares (V1, V4, V6, V7). La validación completa la hace el agente.")
    documento: str
    almacen: str
    origen: Literal["demo", "registrado"] = "registrado"
    trace_id: str | None = None
