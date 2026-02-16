import mysql.connector
import json
from datetime import date, datetime
from flask import Blueprint, render_template, request, flash, redirect, url_for, session

# Importamos SOLO lo que existe en tu archivo utils
from utils import admin_required

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

# --- CONFIGURACIÓN BD ---
DB_CONFIG = { 'host': 'localhost', 'user': 'root', 'password': '', 'database': 'unachdb' }

def get_db_connection():
    try: return mysql.connector.connect(**DB_CONFIG)
    except Exception as e: print(f"Error DB: {e}"); return None

# ==========================================
#  HERRAMIENTAS INTERNAS DE ADMIN.PY
# ==========================================

def serializar_datos(data):
    """Convierte objetos date/datetime a string para que no falle el JSON"""
    if isinstance(data, dict):
        return {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in data.items()}
    return data

def filtrar_cambios(dato_db, dato_form):
    """
    Compara el registro de la BD con los datos del formulario.
    Retorna dos diccionarios solo con los campos que cambiaron.
    """
    cambios_anterior = {}
    cambios_nuevo = {}

    for key, val_nuevo in dato_form.items():
        val_db = dato_db.get(key)

        # Normalización para comparar (Todo a string mayúsculas, None es igual a "")
        str_db = str(val_db).strip().upper() if val_db is not None else ""
        str_form = str(val_nuevo).strip().upper() if val_nuevo is not None else ""

        if str_db != str_form:
            cambios_anterior[key] = val_db
            cambios_nuevo[key] = val_nuevo
            
    return cambios_anterior, cambios_nuevo

def registrar_auditoria(cursor, id_usuario, accion, id_afectado, dato_anterior=None, dato_modificado=None):
    try:
        # Convertimos diccionarios a texto JSON si es necesario
        if isinstance(dato_anterior, dict):
            str_anterior = json.dumps(serializar_datos(dato_anterior), ensure_ascii=False)
        elif dato_anterior is not None:
            str_anterior = str(dato_anterior)
        else:
            str_anterior = None

        if isinstance(dato_modificado, dict):
            str_modificado = json.dumps(serializar_datos(dato_modificado), ensure_ascii=False)
        elif dato_modificado is not None:
            str_modificado = str(dato_modificado)
        else:
            str_modificado = None

        cursor.execute("""
            INSERT INTO auditorias 
            (id_usuario, tabla_afectada, id_registro_afectado, accion, 
             dato_anterior, dato_modificado, 
             fecha_modificacion, hora_modificacion, bandera) 
            VALUES (%s, 'empleados', %s, %s, %s, %s, CURDATE(), CURTIME(), 1)
        """, (id_usuario, id_afectado, accion, str_anterior, str_modificado))
    except Exception as e:
        print(f"Error auditoría: {e}")

# ==========================================
#  RUTAS DEL SISTEMA
# ==========================================

@admin_bp.route('/auditorias')
@admin_required
def auditorias():
    f_plaza = request.args.get('plaza_auditor', '').strip()
    f_fecha = request.args.get('fecha', '')
    f_afectado = request.args.get('id_afectado', '').strip()
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    sql = """
        SELECT A.*, 
               CONCAT(E.nombre, ' ', E.paterno) as nombre_editor,
               E.id_plaza as plaza_editor
        FROM auditorias A
        LEFT JOIN usuarios U ON A.id_usuario = U.id_usuario
        LEFT JOIN empleados E ON U.id_plaza = E.id_plaza
        WHERE A.bandera = 1
    """
    params = []
    if f_plaza:
        sql += " AND E.id_plaza = %s"
        params.append(f_plaza)
    if f_fecha:
        sql += " AND A.fecha_modificacion = %s"
        params.append(f_fecha)
    if f_afectado:
        sql += " AND A.id_registro_afectado = %s"
        params.append(f_afectado)
        
    sql += " ORDER BY A.fecha_modificacion DESC, A.hora_modificacion DESC LIMIT 100"
    
    cursor.execute(sql, params)
    data = cursor.fetchall()
    cursor.close(); conn.close()
    
    return render_template('admin/auditorias.html', auditorias=data)


@admin_bp.route('/empleados', methods=['GET', 'POST'])
@admin_required
def empleados():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    if request.method == 'POST':
        accion = request.form.get('accion_form') 
        id_usuario = session['id_usuario']
        
        try:
            # === 1. CREAR EMPLEADO ===
            if accion == 'crear':
                plaza = request.form['plaza'].strip()
                cursor.execute("SELECT id_plaza FROM empleados WHERE id_plaza = %s", (plaza,))
                if cursor.fetchone():
                    flash(f"Error: La plaza {plaza} ya existe.", "danger")
                else:
                    datos_nuevos = {
                        'nombre': request.form['nombre'].upper(),
                        'paterno': request.form['paterno'].upper(),
                        'materno': request.form['materno'].upper(),
                        'id_categoria': request.form.get('categoria') or None,
                        'id_dependencia': request.form.get('dependencia') or None,
                        'turno': request.form.get('turno'),
                        'fecha_contratacion': request.form.get('fecha_contratacion') or None,
                        'calle': request.form.get('calle', '').upper(),
                        'num_ext': request.form.get('num_ext', ''),
                        'num_int': request.form.get('num_int', ''),
                        'colonia': request.form.get('colonia', '').upper(),
                        'cp': request.form.get('cp', ''),
                        'id_estado': request.form.get('id_estado') or None,
                        'id_municipio': request.form.get('id_municipio') or None
                    }

                    sql = """
                        INSERT INTO empleados 
                        (id_plaza, nombre, paterno, materno, id_categoria, id_dependencia, turno, fecha_contratacion,
                         calle, num_ext, num_int, colonia, cp, id_estado, id_municipio, bandera)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
                    """
                    vals = (plaza, *datos_nuevos.values())
                    cursor.execute(sql, vals)
                    
                    registrar_auditoria(cursor, id_usuario, 'INSERT_EMPLEADO', plaza, None, datos_nuevos)
                    conn.commit()
                    flash(f"Empleado {plaza} registrado correctamente.", "success")

            # === 2. EDITAR EMPLEADO ===
            elif accion == 'editar':
                plaza = request.form['plaza_original']
                
                cursor.execute("SELECT * FROM empleados WHERE id_plaza = %s", (plaza,))
                dato_anterior_full = cursor.fetchone()

                datos_nuevos_full = {
                    'nombre': request.form['nombre'].upper(),
                    'paterno': request.form['paterno'].upper(),
                    'materno': request.form['materno'].upper(),
                    'id_categoria': int(request.form['categoria']) if request.form.get('categoria') else None,
                    'id_dependencia': int(request.form['dependencia']) if request.form.get('dependencia') else None,
                    'turno': request.form.get('turno'),
                    # Fecha contratación excluida
                    'calle': request.form.get('calle', '').upper(),
                    'num_ext': request.form.get('num_ext', ''),
                    'num_int': request.form.get('num_int', ''),
                    'colonia': request.form.get('colonia', '').upper(),
                    'cp': request.form.get('cp', ''),
                    'id_estado': int(request.form['id_estado']) if request.form.get('id_estado') else None,
                    'id_municipio': int(request.form['id_municipio']) if request.form.get('id_municipio') else None
                }

                audit_anterior, audit_nuevo = filtrar_cambios(dato_anterior_full, datos_nuevos_full)

                if audit_anterior:
                    sql = """
                        UPDATE empleados SET 
                            nombre=%s, paterno=%s, materno=%s, id_categoria=%s, id_dependencia=%s, 
                            turno=%s, 
                            calle=%s, num_ext=%s, num_int=%s, colonia=%s, cp=%s, 
                            id_estado=%s, id_municipio=%s
                        WHERE id_plaza=%s
                    """
                    vals = tuple(datos_nuevos_full.values()) + (plaza,)
                    cursor.execute(sql, vals)
                    
                    registrar_auditoria(cursor, id_usuario, 'UPDATE_DATOS_EMPLEADO', plaza, audit_anterior, audit_nuevo)
                    conn.commit()
                    flash(f"Datos del empleado {plaza} actualizados.", "info")
                else:
                    flash("No se detectaron cambios en la información.", "secondary")

            # === 3. CAMBIAR ESTADO ===
            elif accion == 'cambiar_estado':
                plaza = request.form['plaza']
                nuevo_estado = request.form['nuevo_estado']
                
                cursor.execute("SELECT bandera FROM empleados WHERE id_plaza = %s", (plaza,))
                res = cursor.fetchone()
                estado_anterior = str(res['bandera']) if res else '?'

                cursor.execute("UPDATE empleados SET bandera = %s WHERE id_plaza = %s", (nuevo_estado, plaza))
                
                tipo_audit = 'REACTIVAR_EMPLEADO' if nuevo_estado == '1' else 'BAJA_EMPLEADO'
                registrar_auditoria(cursor, id_usuario, tipo_audit, plaza, estado_anterior, nuevo_estado)
                
                conn.commit()
                flash(f"Estado del empleado {plaza} actualizado.", "warning")

        except Exception as e:
            conn.rollback()
            print(f"Error en admin/empleados: {e}")
            flash(f"Error al procesar: {str(e)}", "danger")
            
        return redirect(url_for('admin.empleados'))

    # --- GET: CARGAR VISTA ---
    cursor.execute("SELECT id_categoria, nombre FROM cat_categorias ORDER BY nombre")
    cats = cursor.fetchall()
    cursor.execute("SELECT id_dependencia, nombre FROM dependencias ORDER BY nombre")
    deps = cursor.fetchall()
    try:
        cursor.execute("SELECT id_estado, nombre FROM cat_estados ORDER BY nombre")
        estados = cursor.fetchall()
        cursor.execute("SELECT id_municipio, nombre FROM cat_municipios ORDER BY nombre")
        municipios = cursor.fetchall()
    except: estados = []; municipios = []

    buscar = request.args.get('buscar', '').strip()
    query = """
        SELECT E.*, D.nombre as dep_nombre, C.nombre as cat_nombre
        FROM empleados E
        LEFT JOIN dependencias D ON E.id_dependencia = D.id_dependencia
        LEFT JOIN cat_categorias C ON E.id_categoria = C.id_categoria
        WHERE 1=1
    """
    params = []
    if buscar:
        query += " AND (E.id_plaza LIKE %s OR E.nombre LIKE %s OR E.paterno LIKE %s)"
        wild = f"%{buscar}%"
        params.extend([wild, wild, wild])
        
    query += " ORDER BY E.id_plaza ASC LIMIT 100"
    cursor.execute(query, params)
    empleados_data = cursor.fetchall()
    cursor.close(); conn.close()
    
    return render_template('admin/empleados.html', empleados=empleados_data, categorias=cats, dependencias=deps, estados=estados, municipios=municipios)

# ==========================================
#  RUTAS PLACEHOLDER (CATÁLOGOS)
# ==========================================

@admin_bp.route('/categorias')
@admin_required
def categorias():
    return render_template('admin_list.html', titulo="Catálogo de Categorías", columnas=['ID', 'Nombre', 'Descripción', 'Sueldo'], datos=[])

@admin_bp.route('/dependencias')
@admin_required
def dependencias():
    return render_template('admin_list.html', titulo="Catálogo de Dependencias", columnas=['ID', 'Nombre', 'Clave'], datos=[])

@admin_bp.route('/dep_nomina')
@admin_required
def dep_nomina():
    return render_template('admin_list.html', titulo="Departamentos de Nómina", columnas=['ID', 'Nombre'], datos=[])

@admin_bp.route('/reglas')
@admin_required
def reglas():
    return render_template('admin_list.html', titulo="Reglas de Negocio", columnas=['ID', 'Regla', 'Valor'], datos=[])

@admin_bp.route('/incidencias')
@admin_required
def incidencias():
    return render_template('admin_list.html', titulo="Tipos de Incidencias", columnas=['ID', 'Código', 'Descripción'], datos=[])

@admin_bp.route('/antiguedad')
@admin_required
def antiguedad():
    return render_template('admin_list.html', titulo="Tablas de Antigüedad", columnas=['Años', 'Días'], datos=[])

@admin_bp.route('/historial')
@admin_required
def historial():
    return render_template('admin_list.html', titulo="Historial Global", columnas=['Folio', 'Detalle'], datos=[])