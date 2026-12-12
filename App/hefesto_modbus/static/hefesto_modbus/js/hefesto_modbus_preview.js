/*
 * Vista previa del parser Modbus: decodifica la respuesta de ejemplo con los
 * parametros actuales del formulario (sin guardar) y muestra el valor que
 * extrae cada variable de lectura.
 */
django.jQuery(function ($) {
    'use strict';
    var textarea = $('#id_respuesta_ejemplo');
    if (!textarea.length) {
        return;
    }
    var url = textarea.data('preview-url');
    var panel = $('<div class="modbus-vista-previa-panel"></div>')
        .css({margin: '8px 0', fontFamily: 'monospace', whiteSpace: 'pre-wrap'});
    textarea.closest('.form-row').append(panel);

    var campo = function (fila, nombre) {
        var input = fila.find('[name$="-' + nombre + '"]');
        return input.length ? input.val() : null;
    };

    var filasVariables = function () {
        return $('#variablelectura_set-group tr.form-row')
            .not('.empty-form')
            .filter(function () {
                return !$(this).find('input[name$="-DELETE"]').is(':checked');
            });
    };

    var formatear = function (valor) {
        if (typeof valor === 'number' && !Number.isInteger(valor)) {
            return String(Number(valor.toPrecision(10)));
        }
        return String(valor);
    };

    var describirItem = function (item) {
        if (item.error) {
            return item.nombre + ': ' + item.error;
        }
        var texto = item.nombre + ' = ' + formatear(item.valor);
        if (item.valor_crudo !== item.valor) {
            texto += '  (crudo ' + formatear(item.valor_crudo) + ')';
        }
        return texto + '  [' + item.bytes + ']';
    };

    var celda = function (fila) {
        return fila.find('.modbus-vista-previa');
    };

    var limpiar = function (mensaje) {
        panel.text(mensaje || '').css('color', '');
        filasVariables().each(function () {
            celda($(this)).text('-').css('color', '');
        });
    };

    var mostrar = function (resultado) {
        var lineas = [];
        var trama = resultado.trama || {};
        var resumen = 'Dispositivo ' + trama.dispositivo +
            ', funcion ' + trama.codigo_funcion;
        if (trama.byte_count !== undefined) {
            resumen += ', ' + trama.byte_count + ' bytes de datos';
        }
        if (trama.crc_ok !== null && trama.crc_ok !== undefined) {
            resumen += ', CRC ' + (trama.crc_ok ? 'OK' : 'incorrecto');
        }
        lineas.push(resumen);
        if (trama.datos) {
            lineas.push('Datos: ' + trama.datos);
        }
        (resultado.errores || []).forEach(function (e) {
            lineas.push('Error: ' + e);
        });
        (resultado.advertencias || []).forEach(function (a) {
            lineas.push('Advertencia: ' + a);
        });
        (resultado.variables || []).forEach(function (variable) {
            if (variable.error) {
                lineas.push((variable.nombre || '?') + ': ' + variable.error);
            } else {
                variable.items.forEach(function (item) {
                    lineas.push(describirItem(item));
                });
            }
        });
        panel.text(lineas.join('\n'))
            .css('color', resultado.errores.length ? '#ba2121' : '');

        filasVariables().each(function (indice) {
            var variable = resultado.variables[indice];
            var destino = celda($(this));
            if (!variable) {
                destino.text('-').css('color', '');
            } else if (variable.error) {
                destino.text(variable.error).css('color', '#ba2121');
            } else {
                var conError = variable.items.some(function (i) { return i.error; });
                destino.text(variable.items.map(describirItem).join('\n'))
                    .css({color: conError ? '#ba2121' : '', whiteSpace: 'pre-wrap'});
            }
        });
    };

    var pendiente = null;
    var secuencia = 0;
    var actualizar = function () {
        var respuesta = $.trim(textarea.val());
        if (!respuesta) {
            limpiar('');
            return;
        }
        var variables = filasVariables().map(function () {
            var fila = $(this);
            return {
                nombre: campo(fila, 'nombre'),
                tipo_dato: campo(fila, 'tipo_dato'),
                longitud_texto: campo(fila, 'longitud_texto'),
                byte_order: campo(fila, 'byte_order'),
                desplazamiento: campo(fila, 'desplazamiento'),
                cantidad: campo(fila, 'cantidad'),
                escala: campo(fila, 'escala'),
                offset: campo(fila, 'offset')
            };
        }).get();
        var datos = {
            respuesta: respuesta,
            tipo_conexion: $('#id_tipo_conexion').val(),
            numero_registros: $('#id_numero_registros').val(),
            variables: variables
        };
        var actual = ++secuencia;
        $.ajax({
            url: url,
            type: 'POST',
            contentType: 'application/json',
            data: JSON.stringify(datos),
            headers: {'X-CSRFToken': $('input[name=csrfmiddlewaretoken]').val()}
        }).done(function (resultado) {
            if (actual === secuencia) {
                mostrar(resultado);
            }
        }).fail(function (xhr) {
            if (actual !== secuencia) {
                return;
            }
            var mensaje = (xhr.responseJSON && xhr.responseJSON.error) ||
                'No se pudo calcular la vista previa';
            limpiar(mensaje);
            panel.css('color', '#ba2121');
        });
    };

    var programar = function () {
        clearTimeout(pendiente);
        pendiente = setTimeout(actualizar, 300);
    };

    $('form').on('input change', 'input, select, textarea', programar);
    $(document).on('formset:added formset:removed', programar);
    actualizar();
});
