"""Reglas de negocio deterministas de POL-CRE-PYME-022 (Laboratorios 2 y 4).

Estas funciones NO usan el LLM: se prueban con tests unitarios y las Tools las exponen al agente.
Nunca lanzan excepciones por entradas inválidas: devuelven {"error": ...} para que el agente lo explique.
"""

import calendar
import math
import re
from datetime import date, datetime

from app.domain import repositorio
from app.domain.politica import (
    AJUSTE_CONCENTRACION,
    AVISO,
    CLASIFICACIONES_REEVALUABLES,
    CONCENTRACION_MAXIMA,
    CONFIANZA_MINIMA,
    FACTOR_PLAZO,
    FACTURAS_MINIMAS,
    MARGEN_SECTOR,
    MESES_ANTIGUEDAD_MINIMA,
    MESES_ULTIMA_EVALUACION,
    MESES_VIGENCIA_FACTURA,
    MONEDAS_ADMITIDAS,
    PORCENTAJE_CUOTA,
    TOLERANCIA_ARITMETICA,
    TOPE_MEJORA_CPP,
)

# ----------------------------------------------------------------------------- utilidades


def validar_ruc(ruc) -> str | None:
    ruc = str(ruc or "").strip()
    return None if re.fullmatch(r"(10|20)\d{9}", ruc) else "El RUC debe tener 11 dígitos y empezar con 10 o 20."


def parsear_fecha(texto) -> date | None:
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(texto or "").strip(), formato).date()
        except ValueError:
            pass
    return None


def restar_meses(fecha: date, meses: int) -> date:
    anio, mes = divmod(fecha.month - 1 - meses, 12)
    anio, mes = fecha.year + anio, mes + 1
    return date(anio, mes, min(fecha.day, calendar.monthrange(anio, mes)[1]))


# ----------------------------------------------------------------------------- perfil del cliente


def consultar_perfil(ruc: str) -> dict:
    if error := validar_ruc(ruc):
        return {"error": error}
    perfil = repositorio.buscar_cliente(str(ruc).strip())
    if perfil is None:
        return {"error": f"No se encontró un cliente con RUC {ruc} en la base ficticia."}
    return {**{k: v for k, v in perfil.items() if k != "origen"}, "aviso": AVISO}


# ----------------------------------------------------------------------------- facturas (V1 a V7)


def validar_facturas(ruc: str, fecha_evaluacion: str) -> dict:
    if error := validar_ruc(ruc):
        return {"error": error}
    fecha = parsear_fecha(fecha_evaluacion)
    if fecha is None:
        return {"error": "La fecha de evaluación debe tener el formato AAAA-MM-DD o DD/MM/AAAA."}

    ruc = str(ruc).strip()
    relacionados = set(consultar_perfil(ruc).get("ruc_relacionados", []))
    facturas = repositorio.facturas_presentadas(ruc)   # facturas que el cliente presenta (V1 verifica el emisor)
    if not facturas:
        return {"ruc": ruc, "facturas": [], "mensaje": "No hay facturas registradas para este RUC en la base ficticia."}

    limite_v2, vistos, resultado = restar_meses(fecha, MESES_VIGENCIA_FACTURA), set(), []
    for f in facturas:
        emision = parsear_fecha(f["fecha_emision"])
        incumplidas = []
        if f.get("ruc_emisor") != ruc:
            incumplidas.append(f"V1: el emisor ({f.get('ruc_emisor') or 'no identificado'}) no es el cliente; "
                               "las facturas de compra no sustentan ingresos")
        if emision is None or not (limite_v2 <= emision <= fecha):
            incumplidas.append(f"V2: emitida fuera del rango {limite_v2} a {fecha}")
        if f.get("subtotal") is None or f.get("total") is None:
            incumplidas.append("V3: no se pudo leer el subtotal o el total de la factura")
        elif abs(sum(i or 0 for i in f.get("items") or []) - f["subtotal"]) > TOLERANCIA_ARITMETICA or abs(
            (f["subtotal"] or 0) + (f["igv"] or 0) - (f["total"] or 0)
        ) > TOLERANCIA_ARITMETICA:
            incumplidas.append("V3: la aritmética de ítems, subtotal, IGV y total no cuadra (tolerancia S/ 1.00)")
        if f["numero"] in vistos:
            incumplidas.append("V4: número de factura duplicado")
        if f["ruc_cliente"] and f["ruc_cliente"] in relacionados:
            incumplidas.append("V5: venta a parte relacionada")
        if f["moneda"] not in MONEDAS_ADMITIDAS:
            incumplidas.append("V6: moneda no admitida")
        vistos.add(f["numero"])
        resultado.append({
            "numero": f["numero"], "emisor": f.get("emisor"), "fecha_emision": f["fecha_emision"], "cliente": f["cliente"],
            "moneda": f["moneda"], "subtotal": f["subtotal"], "igv": f["igv"], "total": f["total"],
            "valida": not incumplidas,
            "reglas_incumplidas": incumplidas,
            "campos_a_confirmar": [c for c, v in (f.get("confianza") or {}).items() if v < CONFIANZA_MINIMA],   # V7
            "requiere_tipo_cambio": f["moneda"] == "USD",                                           # V6
        })

    validas = [r for r in resultado if r["valida"]]
    return {
        "ruc": ruc, "fecha_evaluacion": fecha.isoformat(), "facturas": resultado,
        "resumen": {
            "presentadas": len(resultado), "validas": len(validas),
            "meses_calendario_validos": len({r["fecha_emision"][:7] for r in validas}),
            "con_campos_a_confirmar": [r["numero"] for r in validas if r["campos_a_confirmar"]],
            "en_usd": [r["numero"] for r in validas if r["requiere_tipo_cambio"]],
        },
        "aviso": AVISO,
    }


# ----------------------------------------------------------------------------- tipo de cambio (V6)


def consultar_tipo_cambio(fecha: str, moneda: str = "USD") -> dict:
    dia = parsear_fecha(fecha)
    if dia is None:
        return {"error": "La fecha debe tener el formato AAAA-MM-DD o DD/MM/AAAA."}
    moneda = (moneda or "").strip().upper()
    if moneda == "PEN":
        return {"moneda": "PEN", "mensaje": "Los montos en PEN no requieren conversión."}
    if moneda != "USD":
        return {"error": f"Moneda {moneda} no admitida: la regla V6 solo acepta PEN o USD."}
    tabla = repositorio.tipos_cambio()
    registro = next((v for v in tabla["valores"] if v["fecha"] == dia.isoformat()), None)
    if registro is None:
        return {"error": f"No hay tipo de cambio registrado para {dia.isoformat()} (la tabla solo tiene días hábiles). "
                         "No se usa el de otra fecha: la política exige el del día de evaluación."}
    return {"moneda": "USD", **registro, "fuente": tabla["fuente"], "aviso": AVISO}


# ----------------------------------------------------------------------------- cálculo de la oferta


def calcular_oferta(ruc: str, fecha_evaluacion: str, plazo_meses: int,
                    tipo_cambio_usd: float | None = None, totales_confirmados: bool = False) -> dict:
    perfil = consultar_perfil(ruc)
    if "error" in perfil:
        return perfil
    fecha = parsear_fecha(fecha_evaluacion)
    if fecha is None:
        return {"error": "La fecha de evaluación debe tener el formato AAAA-MM-DD o DD/MM/AAAA."}
    if isinstance(plazo_meses, bool) or not isinstance(plazo_meses, int) or plazo_meses not in FACTOR_PLAZO:
        return {"error": f"Plazo no admitido: usa uno de {sorted(FACTOR_PLAZO)} meses (tabla 4.2)."}
    if tipo_cambio_usd is not None and (
        isinstance(tipo_cambio_usd, bool) or not isinstance(tipo_cambio_usd, (int, float))
        or not math.isfinite(tipo_cambio_usd) or tipo_cambio_usd <= 0
    ):
        return {"error": "El tipo de cambio debe ser un valor numérico, finito y estrictamente positivo."}

    # Sección 2: requisitos para la reevaluación
    requisitos = []
    if perfil["clasificacion"] not in CLASIFICACIONES_REEVALUABLES:
        requisitos.append(f"Clasificación {perfil['clasificacion']}: no se reevalúa (solo Normal o CPP).")
    if parsear_fecha(perfil["cliente_desde"]) > restar_meses(fecha, MESES_ANTIGUEDAD_MINIMA):
        requisitos.append("Antigüedad menor a 12 meses como cliente.")
    if parsear_fecha(perfil["fecha_ultima_evaluacion"]) > restar_meses(fecha, MESES_ULTIMA_EVALUACION):
        requisitos.append("La última evaluación tiene 6 meses o menos.")
    if requisitos:
        return {"estado": "NO_CUMPLE_REQUISITOS", "ruc": ruc, "requisitos_incumplidos": requisitos, "aviso": AVISO}

    validacion = validar_facturas(ruc, fecha_evaluacion)
    validas = [f for f in validacion["facturas"] if f["valida"]]
    if len(validas) < FACTURAS_MINIMAS or len({f["fecha_emision"][:7] for f in validas}) < FACTURAS_MINIMAS:
        return {"estado": "NO_CUMPLE_REQUISITOS", "ruc": ruc,
                "requisitos_incumplidos": ["Se requieren al menos 3 facturas válidas en 3 meses calendario distintos."],
                "resumen_facturas": validacion.get("resumen"), "aviso": AVISO}

    pendientes = {f["numero"]: f["campos_a_confirmar"] for f in validas if f["campos_a_confirmar"]}
    if pendientes and not totales_confirmados:
        return {"estado": "REQUIERE_CONFIRMACION", "ruc": ruc, "campos_a_confirmar": pendientes,
                "mensaje": "Regla V7: el especialista debe confirmar estos valores antes de usarlos."}
    if any(f["moneda"] == "USD" for f in validas) and tipo_cambio_usd is None:
        return {"estado": "FALTA_TIPO_CAMBIO", "ruc": ruc,
                "mensaje": "Hay facturas en USD (regla V6): consulta el tipo de cambio de compra del día de "
                           "evaluación y vuelve a llamar con tipo_cambio_usd."}

    # Paso 1: IMS (valor de venta sin IGV, en PEN)
    ventas = [(f["cliente"], f["subtotal"] * (tipo_cambio_usd if f["moneda"] == "USD" else 1)) for f in validas]
    total_ventas = sum(v for _, v in ventas)
    meses = len({f["fecha_emision"][:7] for f in validas})
    ims = total_ventas / meses
    # Paso 2: concentración en un comprador
    por_comprador: dict[str, float] = {}
    for comprador, v in ventas:
        por_comprador[comprador] = por_comprador.get(comprador, 0) + v
    mayor_comprador, ventas_mayor = max(por_comprador.items(), key=lambda x: x[1])
    concentracion = ventas_mayor / total_ventas
    ims_ajustado = ims * AJUSTE_CONCENTRACION if concentracion > CONCENTRACION_MAXIMA else ims
    # Pasos 3 a 5
    flujo = ims_ajustado * MARGEN_SECTOR[perfil["sector"]]
    cuota = max(flujo * PORCENTAJE_CUOTA - perfil["cuotas_vigentes"], 0)
    monto = cuota * FACTOR_PLAZO[plazo_meses]

    # Sección 5: decisión frente a la oferta vigente
    vigente = perfil["oferta_vigente"]["monto"]
    tope_cpp = False
    if perfil["clasificacion"] == "CPP" and monto > vigente * (1 + TOPE_MEJORA_CPP):
        monto, tope_cpp = vigente * (1 + TOPE_MEJORA_CPP), True
    mejora = monto / vigente - 1
    if monto <= vigente:
        decision = "Mantener la oferta vigente (las facturas no mejoran la oferta)"
    elif mejora > 1.50 or monto > 300_000:
        decision = "No proponer monto: derivar al Comité de Créditos Pyme"
    elif mejora > 0.50:
        decision = "Proponer y derivar a un analista de Riesgos Pyme (48 horas hábiles)"
    else:
        decision = "Mejora automática, sujeta a la firma del contrato"

    return {
        "estado": "CALCULADO", "ruc": ruc, "razon_social": perfil["razon_social"],
        "fecha_evaluacion": fecha.isoformat(), "plazo_meses": plazo_meses,
        "facturas_usadas": [f["numero"] for f in validas], "tipo_cambio_usd": tipo_cambio_usd,
        "paso_1_ims": round(ims, 2), "paso_2_concentracion": f"{mayor_comprador}: {concentracion:.2%}",
        "paso_2_ims_ajustado": round(ims_ajustado, 2),
        "paso_3_flujo_disponible": round(flujo, 2), "margen_sector": MARGEN_SECTOR[perfil["sector"]],
        "paso_4_cuota_maxima": round(cuota, 2), "cuotas_vigentes": perfil["cuotas_vigentes"],
        "paso_5_monto_maximo": round(monto, 2), "factor_plazo": FACTOR_PLAZO[plazo_meses],
        "oferta_vigente": vigente, "mejora": f"{mejora:.2%}", "tope_cpp_aplicado": tope_cpp,
        "decision": decision, "aviso": AVISO,
    }


def resumen_para_aprobacion(ruc: str, fecha_evaluacion: str, plazo_meses, tipo_cambio_usd) -> list[str]:
    """Lo que el asesor confirma al aprobar calcular_oferta (HITL), en lenguaje de negocio con la regla de referencia."""
    nombres = {"InvoiceTotal": "el importe total", "SubTotal": "el valor de venta", "TotalTax": "el IGV",
               "InvoiceDate": "la fecha de emisión", "VendorTaxId": "el RUC del emisor"}
    fecha = parsear_fecha(fecha_evaluacion)
    fecha_texto = fecha.strftime("%d/%m/%Y") if fecha else fecha_evaluacion
    detalle = [f"Se calculará la oferta al {fecha_texto}, a un plazo de {plazo_meses} meses."]
    validacion = validar_facturas(ruc, fecha_evaluacion)
    resumen = validacion.get("resumen") or {}
    if resumen:
        excluidas = resumen["presentadas"] - resumen["validas"]
        texto = (f"Se usarán {resumen['validas']} de {resumen['presentadas']} facturas, "
                 f"de {resumen['meses_calendario_validos']} meses distintos")
        detalle.append(texto + (f"; {excluidas} no sustenta(n) ingresos y no se considera(n)." if excluidas else "."))
    pendientes = {f["numero"]: f["campos_a_confirmar"] for f in validacion.get("facturas", [])
                  if f["valida"] and f["campos_a_confirmar"]}
    for numero, campos in pendientes.items():
        leidos = ", ".join(nombres.get(c, c) for c in campos)
        detalle.append(f"Revisé {leidos} de la factura {numero}: la lectura automática tuvo baja confianza (regla V7).")
    if resumen.get("en_usd"):
        tc = f"S/ {tipo_cambio_usd} por dólar" if tipo_cambio_usd else "el tipo de cambio del día de evaluación"
        detalle.append(f"La factura {', '.join(resumen['en_usd'])} está en dólares y se convertirá con {tc} (regla V6).")
    return detalle
