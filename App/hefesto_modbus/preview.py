"""
Vista previa del parser Modbus.

Decodifica una trama de respuesta de ejemplo (por ejemplo, copiada del manual
del fabricante) con los parametros de las variables de lectura, sin consultar
al equipo ni guardar nada. Usa las mismas funciones que el daemon
(`services.extract_data`), asi el valor mostrado es el mismo que se guardaria.
"""
import re
import struct

from . import services, utils

EXCEPCIONES_MODBUS = {
    1: "Funcion ilegal",
    2: "Direccion de datos ilegal",
    3: "Valor de datos ilegal",
    4: "Falla del dispositivo esclavo",
    5: "Reconocimiento (procesando)",
    6: "Dispositivo esclavo ocupado",
    8: "Error de paridad de memoria",
    10: "Gateway: ruta no disponible",
    11: "Gateway: el dispositivo no responde",
}


class TramaInvalida(Exception):
    pass


def parse_hex(texto):
    """
    Convierte texto hexadecimal a bytes. Acepta separadores (espacios, comas,
    dos puntos, guiones) y prefijos 0x. Ej: "01 03 04 0x00,0x0A" -> b"..."
    """
    if texto is None:
        raise TramaInvalida("La trama esta vacia")
    limpio = re.sub(r"0[xX]", "", texto)
    limpio = re.sub(r"[\s,:;\-]", "", limpio)
    if not limpio:
        raise TramaInvalida("La trama esta vacia")
    if re.search(r"[^0-9a-fA-F]", limpio):
        raise TramaInvalida("La trama contiene caracteres que no son hex")
    if len(limpio) % 2:
        raise TramaInvalida("La trama tiene un numero impar de digitos hex")
    return bytes.fromhex(limpio)


def analizar_trama(response_raw, tipo_conexion, numero_registros=None):
    """
    Separa la trama completa en sus partes y devuelve los bytes de datos.

    :return: (info, datos, errores, advertencias)
    """
    errores = []
    advertencias = []
    info = {"crc_ok": None}

    if tipo_conexion == "TCP/TCP":
        if len(response_raw) < 9:
            raise TramaInvalida(
                "Una respuesta TCP necesita al menos 9 bytes "
                "(MBAP 7 + funcion + byte count)"
            )
        longitud = int.from_bytes(response_raw[4:6], "big")
        if len(response_raw[6:]) != longitud:
            advertencias.append(
                f"El encabezado MBAP indica {longitud} bytes y siguen "
                f"{len(response_raw[6:])}"
            )
        pdu = response_raw[6:]
        info["transaccion"] = int.from_bytes(response_raw[0:2], "big")
    else:
        if len(response_raw) < 5:
            raise TramaInvalida(
                "Una respuesta RTU necesita al menos 5 bytes "
                "(id + funcion + byte count + CRC)"
            )
        crc_recibido = response_raw[-2:]
        crc_esperado = utils.crc16(response_raw[:-2]).to_bytes(2, "big")
        info["crc_ok"] = crc_recibido == crc_esperado
        info["crc_recibido"] = crc_recibido.hex(" ")
        info["crc_esperado"] = crc_esperado.hex(" ")
        if not info["crc_ok"]:
            advertencias.append(
                f"CRC incorrecto: recibido {info['crc_recibido']}, "
                f"esperado {info['crc_esperado']}"
            )
        pdu = response_raw[:-2]

    info["dispositivo"] = pdu[0]
    info["codigo_funcion"] = pdu[1]

    if pdu[1] & 0x80:
        codigo = pdu[2] if len(pdu) > 2 else None
        descripcion = EXCEPCIONES_MODBUS.get(codigo, "Desconocida")
        errores.append(
            f"El equipo respondio con la excepcion {codigo}: {descripcion}"
        )
        return info, b"", errores, advertencias

    byte_count = pdu[2]
    datos = pdu[3:]
    info["byte_count"] = byte_count
    if len(datos) != byte_count:
        advertencias.append(
            f"El byte count indica {byte_count} bytes de datos y la trama "
            f"trae {len(datos)}"
        )
    if numero_registros and byte_count != numero_registros * 2:
        advertencias.append(
            f"La consulta pide {numero_registros} registros "
            f"({numero_registros * 2} bytes) y la respuesta trae "
            f"{byte_count} bytes"
        )
    info["datos"] = datos.hex(" ")
    return info, datos, errores, advertencias


def _validar_variable(var):
    longitud = (var.longitud_texto or 1) if var.tipo_dato == "s" else 1
    try:
        size = struct.calcsize(var.tipo_dato) * longitud
    except struct.error:
        return "Tipo de dato invalido"
    if var.tipo_dato != "s" and size > 1 and len(var.byte_order) != size:
        return (
            f"El byte order {var.byte_order} no sirve para un dato de "
            f"{size} bytes"
        )
    return None


def decodificar_variable(datos, var):
    """
    Extrae los valores de una variable de lectura a partir de los bytes de
    datos (sin encabezado ni CRC).
    """
    resultado = {"nombre": var.nombre, "error": None, "items": []}
    error = _validar_variable(var)
    if error:
        resultado["error"] = error
        return resultado

    longitud = (var.longitud_texto or 1) if var.tipo_dato == "s" else 1
    size = struct.calcsize(var.tipo_dato) * longitud
    for item in range(1, (var.cantidad or 1) + 1):
        inicio = var.desplazamiento + (item - 1) * size
        nombre = var.nombre if var.cantidad <= 1 else f"{var.nombre}{item}"
        entrada = {
            "nombre": nombre,
            "inicio": inicio,
            "bytes": datos[inicio : inicio + size].hex(" "),  # noqa: E203
            "valor_crudo": None,
            "valor": None,
            "error": None,
        }
        try:
            crudo = services.extract_data(datos, var, item)
        except services.IncorrectSize:
            entrada["error"] = (
                f"Faltan datos: necesita los bytes {inicio} a "
                f"{inicio + size - 1} y la respuesta tiene {len(datos)}"
            )
        else:
            if var.tipo_dato == "s":
                texto = crudo.decode(errors="replace").replace("\x00", "")
                entrada["valor_crudo"] = texto
                entrada["valor"] = texto
            else:
                entrada["valor_crudo"] = crudo
                entrada["valor"] = services.escalar_valor(crudo, var)
        resultado["items"].append(entrada)
    return resultado


def decodificar_respuesta(
    response_raw, tipo_conexion, variables, numero_registros=None
):
    """
    Decodifica una trama de respuesta completa (con encabezado y CRC/MBAP)
    para una lista de variables de lectura (instancias de VariableLectura o
    cualquier objeto con los mismos atributos).
    """
    if isinstance(response_raw, str):
        response_raw = parse_hex(response_raw)
    info, datos, errores, advertencias = analizar_trama(
        response_raw, tipo_conexion, numero_registros
    )
    variables_resultado = []
    if not errores:
        variables_resultado = [
            decodificar_variable(datos, var) for var in variables
        ]
    return {
        "trama": info,
        "errores": errores,
        "advertencias": advertencias,
        "variables": variables_resultado,
    }
