from fastapi import APIRouter, Depends, File, Path, UploadFile

from app.api.dependencies import get_documentos
from app.documents.service import DocumentosService
from app.schemas.chat import ErrorResponse
from app.schemas.documentos import RUC, ClienteRequest, ClienteResumen, FacturaCargada

router = APIRouter(tags=["Clientes y facturas"])
ERRORES = {
    404: {"model": ErrorResponse, "description": "Cliente inexistente"},
    409: {"model": ErrorResponse, "description": "El RUC pertenece a la base de demo"},
    415: {"model": ErrorResponse, "description": "Formato o tamaño de archivo no admitido"},
    422: {"model": ErrorResponse, "description": "Entrada inválida o documento rechazado (no es factura o contiene instrucciones)"},
    503: {"model": ErrorResponse, "description": "Document Intelligence o Content Safety no disponibles"},
}


@router.get("/clientes", response_model=list[ClienteResumen], summary="Clientes disponibles para evaluar")
async def listar_clientes(servicio: DocumentosService = Depends(get_documentos)) -> list[ClienteResumen]:
    return servicio.listar_clientes()


@router.post("/clientes", response_model=ClienteResumen, status_code=201, responses=ERRORES,
             summary="Registrar o actualizar el perfil de un cliente")
async def registrar_cliente(cuerpo: ClienteRequest, servicio: DocumentosService = Depends(get_documentos)) -> ClienteResumen:
    """Registra los datos del perfil que exige la política y que no figuran en las facturas
    (clasificación, antigüedad, última evaluación, cuotas vigentes y oferta vigente)."""
    return await servicio.registrar_cliente(cuerpo)


@router.get("/clientes/{ruc}/facturas", response_model=list[FacturaCargada], responses={404: ERRORES[404]},
            summary="Facturas presentadas por un cliente")
async def listar_facturas(ruc: str = Path(..., pattern=RUC),
                          servicio: DocumentosService = Depends(get_documentos)) -> list[FacturaCargada]:
    return servicio.listar_facturas(ruc)


@router.post("/clientes/{ruc}/facturas", response_model=FacturaCargada, status_code=201, responses=ERRORES,
             summary="Cargar una factura (PDF, PNG o JPG) y extraerla con Document Intelligence")
async def cargar_factura(ruc: str = Path(..., pattern=RUC), archivo: UploadFile = File(...),
                         servicio: DocumentosService = Depends(get_documentos)) -> FacturaCargada:
    """Guarda el documento, lo procesa con `prebuilt-invoice`, revisa su texto con Prompt Shields y lo deja
    disponible para que el agente lo valide con las reglas V1 a V7."""
    contenido = await archivo.read()
    return await servicio.cargar_factura(ruc, archivo.filename or "factura.pdf", contenido, archivo.content_type)
