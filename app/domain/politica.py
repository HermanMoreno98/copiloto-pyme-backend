"""Parámetros de la política POL-CRE-PYME-022 (documento sintético) usados por el cálculo."""

MARGEN_SECTOR = {             # tabla 4.1
    "Panadería y alimentos": 0.14,
    "Textil y confección": 0.11,
    "Comercio minorista": 0.08,
    "Servicios profesionales": 0.18,
    "Transporte": 0.10,
}
FACTOR_PLAZO = {6: 5.59, 12: 10.52, 18: 14.89, 24: 18.75, 36: 25.17}   # tabla 4.2 (TEA referencial 28 %)

CLASIFICACIONES_REEVALUABLES = ("Normal", "CPP")
MESES_ANTIGUEDAD_MINIMA = 12
MESES_ULTIMA_EVALUACION = 6
MESES_VIGENCIA_FACTURA = 6          # regla V2
FACTURAS_MINIMAS = 3
TOLERANCIA_ARITMETICA = 1.00        # regla V3 (S/)
CONFIANZA_MINIMA = 0.80             # regla V7
CONCENTRACION_MAXIMA = 0.60         # paso 2
AJUSTE_CONCENTRACION = 0.80
PORCENTAJE_CUOTA = 0.45             # paso 4
TOPE_MEJORA_CPP = 0.25
MONEDAS_ADMITIDAS = ("PEN", "USD")  # regla V6

AVISO = "Datos simulados con fines de capacitación; no corresponden a clientes ni sistemas reales."
