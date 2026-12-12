import json
import math

from django.contrib import admin
from django.http import JsonResponse
from django.urls import path
from django.utils.safestring import mark_safe
from django.utils.timezone import now

# Register your models here.
from . import forms, models, preview

MAX_CANTIDAD_VISTA_PREVIA = 128


def _json_seguro(valor):
    """NaN e infinito no son JSON valido: se envian como texto."""
    if isinstance(valor, float) and not math.isfinite(valor):
        return str(valor)
    if isinstance(valor, dict):
        return {k: _json_seguro(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_json_seguro(v) for v in valor]
    return valor


def _variable_desde_datos(datos):
    """Crea una VariableLectura sin guardar a partir de los datos del form."""
    tipo_dato = datos.get("tipo_dato") or ">h"
    longitud = int(datos.get("longitud_texto") or 1)
    variable = models.VariableLectura(
        nombre=str(datos.get("nombre") or "").strip() or "(sin nombre)",
        tipo_dato=tipo_dato,
        byte_order=datos.get("byte_order") or "AB",
        longitud_texto=longitud if tipo_dato == "s" else 1,
        desplazamiento=int(datos.get("desplazamiento") or 0),
        cantidad=int(datos.get("cantidad") or 1),
        escala=float(datos.get("escala") or 1),
        offset=float(datos.get("offset") or 0),
    )
    if variable.tipo_dato not in dict(models.TIPOS_DATOS):
        raise ValueError("Tipo de dato invalido")
    if variable.byte_order not in dict(models.BYTE_ORDERS):
        raise ValueError("Byte order invalido")
    if variable.desplazamiento < 0 or variable.longitud_texto < 1:
        raise ValueError("Desplazamiento o longitud invalidos")
    if not 1 <= variable.cantidad <= MAX_CANTIDAD_VISTA_PREVIA:
        raise ValueError(
            f"La cantidad debe estar entre 1 y {MAX_CANTIDAD_VISTA_PREVIA}"
        )
    return variable


class VariableLecturaInline(admin.TabularInline):
    model = models.VariableLectura
    extra = 0
    readonly_fields = ["vista_previa"]

    @admin.display(description="Vista previa")
    def vista_previa(self, obj):
        return mark_safe('<span class="modbus-vista-previa">-</span>')

    def get_extra(self, request, obj=None, **kwargs):
        if not obj:
            return 0
        return self.extra

    class Media:
        js = (
            r"admin/js/jquery.init.js",
            r"hefesto_modbus/js/hefesto_modbus_ascii.js",
        )


class VariableEscrituraInline(admin.TabularInline):
    model = models.VariableEscritura
    extra = 0

    def get_extra(self, request, obj=None, **kwargs):
        if not obj:
            return 0
        return self.extra


class ConsultaModelAdmin(admin.ModelAdmin):
    def habilitar_consulta(self, request, queryset):
        """
        habilita las consultas seleccionadas
        """
        for consulta in queryset.all():
            consulta.habilitada = True
            consulta.save()

    def deshabilitar_consulta(self, request, queryset):
        """
        deshabilita las consultas seleccionadas
        """
        for consulta in queryset.all():
            consulta.habilitada = False
            consulta.save()

    def realizar_consulta(self, request, queryset):
        """
        pone en cola inmediatamente las consultas seleccionadas
        """
        queryset.update(proximo_request=now())

    habilitar_consulta.short_description = (
        "Habilitar las consultas seleccionada/s"
    )
    deshabilitar_consulta.short_description = (
        "Deshabilitar las consultas seleccionada/s"
    )
    realizar_consulta.short_description = (
        "Realizar las consulta seleccionada/s"
    )
    def get_urls(self):
        urls = [
            path(
                "vista-previa/",
                self.admin_site.admin_view(self.vista_previa_view),
                name="hefesto_modbus_consulta_vista_previa",
            )
        ]
        return urls + super().get_urls()

    def vista_previa_view(self, request):
        """
        Decodifica la respuesta de ejemplo con los parametros que estan en
        el formulario (sin guardar y sin consultar al equipo).
        """
        if request.method != "POST":
            return JsonResponse({"error": "Metodo no permitido"}, status=405)
        if not (
            self.has_change_permission(request)
            or self.has_add_permission(request)
        ):
            return JsonResponse({"error": "Sin permiso"}, status=403)
        try:
            datos = json.loads(request.body or b"{}")
            numero_registros = int(datos.get("numero_registros") or 0)
            respuesta = preview.parse_hex(datos.get("respuesta"))
        except preview.TramaInvalida as e:
            return JsonResponse({"error": str(e)}, status=400)
        except (ValueError, TypeError, AttributeError):
            return JsonResponse({"error": "Datos invalidos"}, status=400)

        variables, errores_variables = [], {}
        for indice, datos_variable in enumerate(datos.get("variables") or []):
            try:
                variables.append(_variable_desde_datos(datos_variable))
            except (ValueError, TypeError, AttributeError) as e:
                nombre = (
                    datos_variable.get("nombre")
                    if isinstance(datos_variable, dict)
                    else None
                )
                errores_variables[indice] = {
                    "nombre": str(nombre or f"Variable {indice + 1}"),
                    "error": str(e) or "Datos invalidos",
                    "items": [],
                }
                variables.append(None)

        try:
            resultado = preview.decodificar_respuesta(
                respuesta,
                datos.get("tipo_conexion") or "RTU/SERIAL",
                [v for v in variables if v is not None],
                numero_registros=numero_registros or None,
            )
        except preview.TramaInvalida as e:
            return JsonResponse({"error": str(e)}, status=400)

        # Devuelve una entrada por cada fila del formulario, en orden
        decodificadas = iter(resultado["variables"])
        filas = []
        for indice, variable in enumerate(variables):
            if variable is None:
                filas.append(errores_variables[indice])
            elif resultado["errores"]:
                filas.append(
                    {"nombre": variable.nombre, "error": None, "items": []}
                )
            else:
                filas.append(next(decodificadas))
        resultado["variables"] = filas
        return JsonResponse(_json_seguro(resultado))

    save_as = True
    inlines = [VariableLecturaInline, VariableEscrituraInline]
    actions = [
        "realizar_consulta",
        "habilitar_consulta",
        "deshabilitar_consulta",
    ]
    list_display = [
        "nombre",
        "habilitada",
        "dispositivos",
        "intervalo_muestreo",
        "proximo_request",
        "registro_inicio",
        "numero_registros",
    ]
    list_filter = ["habilitada", "dispositivos", "intervalo_muestreo"]
    form = forms.ConsultaForm
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("nombre", "habilitada"),
                    ("tiempo_espera", "intervalo_muestreo"),
                    "tipo_conexion",
                )
            },
        ),
        (
            "CONEXION SERIAL",
            {
                "fields": (
                    ("puerto_serial", "baudrate"),
                    ("numero_bytes", "paridad", "bit_parada"),
                ),
                "classes": ["conexion_serial"],
            },
        ),
        (
            "CONEXION TCP",
            {"fields": (("puerto_tcp", "ip"),), "classes": ["conexion_tcp"]},
        ),
        (
            "DISPOSITIVOS",
            {
                "fields": (
                    ("dispositivos", "codigo_funcion"),
                    ("registro_inicio", "numero_registros"),
                )
            },
        ),
        (
            "VISTA PREVIA DEL PARSER",
            {
                "fields": ("respuesta_ejemplo",),
                "classes": ["modbus-vista-previa-fieldset"],
                "description": (
                    "Pegue una respuesta de ejemplo para ver en vivo el "
                    "valor que extrae cada variable de lectura con los "
                    "parametros actuales. No consulta al equipo."
                ),
            },
        ),
    )

    class Media:
        js = (
            r"admin/js/jquery.init.js",
            r"hefesto_modbus/js/hefesto_modbus.js",
            r"hefesto_modbus/js/hefesto_modbus_preview.js",
        )


@admin.register(models.ModbusTimeSerie)
class ModbusTimeSerieAdmin(admin.ModelAdmin):
    list_display = [
        "time",
        "name",
        "value",
        "dev_id",
        "variable",
        "request_raw",
        "response_raw",
        "crc_ok",
    ]
    list_filter = ["name", "dev_id", "variable", "crc_ok"]


admin.site.register(models.Consulta, ConsultaModelAdmin)
