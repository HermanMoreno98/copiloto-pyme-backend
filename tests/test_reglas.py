"""Reglas deterministas de POL-CRE-PYME-022: mismos casos verificados en los laboratorios 2, 4 y 5."""

import pytest

from app.domain import reglas


class TestPerfil:
    def test_cliente_existente(self):
        perfil = reglas.consultar_perfil("20999999975")
        assert perfil["razon_social"].startswith("Panificadora Santa Rosa")
        assert perfil["clasificacion"] == "Normal"

    @pytest.mark.parametrize("ruc", ["12345", "30999999975", "", None])
    def test_ruc_con_formato_invalido(self, ruc):
        assert "11 dígitos" in reglas.consultar_perfil(ruc)["error"]

    def test_cliente_inexistente_no_inventa_datos(self):
        assert "No se encontró" in reglas.consultar_perfil("20999999999")["error"]


class TestFacturas:
    def test_panificadora_cumple_v1_a_v7(self):
        resultado = reglas.validar_facturas("20999999975", "2026-11-05")
        assert resultado["resumen"]["validas"] == 4
        assert resultado["resumen"]["meses_calendario_validos"] == 3

    def test_v2_excluye_facturas_antiguas(self):
        resultado = reglas.validar_facturas("20999999975", "2027-03-15")
        excluidas = [f for f in resultado["facturas"] if not f["valida"]]
        assert len(excluidas) == 2
        assert all(r.startswith("V2") for f in excluidas for r in f["reglas_incumplidas"])

    def test_v6_y_v7_en_textiles(self):
        resumen = reglas.validar_facturas("20999999967", "2026-11-05")["resumen"]
        assert resumen["en_usd"] == ["F002-00001231"]
        assert len(resumen["con_campos_a_confirmar"]) == 3

    def test_fecha_invalida(self):
        assert "formato" in reglas.validar_facturas("20999999975", "5 de noviembre")["error"]


class TestTipoCambio:
    def test_dia_habil(self):
        assert reglas.consultar_tipo_cambio("2026-11-05")["compra"] == 3.745

    def test_fin_de_semana_no_usa_otra_fecha(self):
        assert "No hay tipo de cambio" in reglas.consultar_tipo_cambio("2026-11-07")["error"]

    def test_moneda_no_admitida_por_v6(self):
        assert "V6" in reglas.consultar_tipo_cambio("2026-11-05", "EUR")["error"]


class TestCalculoOferta:
    def test_ejemplo_resuelto_de_la_politica(self):
        resultado = reglas.calcular_oferta("20999999975", "2026-11-05", 24)
        assert resultado["paso_5_monto_maximo"] == pytest.approx(6090.84, abs=0.01)
        assert resultado["mejora"] == "21.82%"
        assert resultado["decision"].startswith("Mejora automática")

    def test_textiles_con_tipo_de_cambio_y_v7_confirmada(self):
        resultado = reglas.calcular_oferta("20999999967", "2026-11-05", 24, 3.745, totales_confirmados=True)
        assert resultado["paso_5_monto_maximo"] == pytest.approx(21764.88, abs=0.01)
        assert resultado["tope_cpp_aplicado"] is False

    def test_v7_sin_confirmar_no_calcula(self):
        assert reglas.calcular_oferta("20999999967", "2026-11-05", 24, 3.745)["estado"] == "REQUIERE_CONFIRMACION"

    def test_usd_sin_tipo_de_cambio_no_calcula(self):
        resultado = reglas.calcular_oferta("20999999967", "2026-11-05", 24, totales_confirmados=True)
        assert resultado["estado"] == "FALTA_TIPO_CAMBIO"

    def test_clasificacion_deficiente_no_se_reevalua(self):
        assert reglas.calcular_oferta("20999999983", "2026-11-05", 12)["estado"] == "NO_CUMPLE_REQUISITOS"

    @pytest.mark.parametrize("plazo", [30, 0, True, "24"])
    def test_plazo_no_admitido(self, plazo):
        assert "Plazo no admitido" in reglas.calcular_oferta("20999999975", "2026-11-05", plazo)["error"]

    @pytest.mark.parametrize("tc", [0, -3.7, float("nan"), float("inf")])
    def test_tipo_de_cambio_invalido(self, tc):
        assert "tipo de cambio" in reglas.calcular_oferta("20999999967", "2026-11-05", 24, tc, True)["error"]


def test_resumen_para_aprobacion_explica_v6_y_v7():
    detalle = " ".join(reglas.resumen_para_aprobacion("20999999967", "2026-11-05", 24, 3.745))
    assert "V7" in detalle and "V6" in detalle and "F002-00001231" in detalle
