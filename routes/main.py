import os
import json
import mysql.connector
from datetime import date
from mysql.connector import Error
from flask import Blueprint, render_template, request, redirect, url_for, flash, session, current_app, jsonify
from werkzeug.security import check_password_hash
from datetime import datetime

# IMPORTAMOS LAS UTILIDADES
from utils import procesar_excel, procesar_pdf, sanitizar_datos, calcular_fecha_real, CODIGOS_INCIDENCIAS

main_bp = Blueprint('main', __name__)

DB_CONFIG = { 'host': 'localhost', 'user': 'root', 'password': '', 'database': 'unachdb' }

def get_db_connection():
    try: return mysql.connector.connect(**DB_CONFIG)
    except Error as e: print(f"Error DB: {e}"); return None

# --- FUNCIONES AUXILIARES DE BD ---

def verificar_capturista(id_capturista):
    conn = get_db_connection()
    if not conn: return False
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id_usuario FROM USUARIOS WHERE id_usuario = %s", (id_capturista,))
        return cursor.fetchone() is not None
    except: return False
    finally: cursor.close(); conn.close()

def guardar_incidencias_bd(empleado_obj, periodo, dependencia, id_capturista):
    conn = get_db_connection()
    if not conn: return 0, ["Error Conexión"]
    cursor = conn.cursor()
    count = 0; errores = []
    try:
        cursor.execute("SELECT id_plaza FROM empleados WHERE id_plaza = %s", (empleado_obj['plaza'],))
        if cursor.fetchone():
            cursor.execute("""
                INSERT INTO auditorias 
                (id_usuario, tabla_afectada, id_registro_afectado, accion, fecha_modificacion, hora_modificacion, bandera) 
                VALUES (%s, 'reg_incidencias', %s, 'INSERT_LOTE', CURDATE(), CURTIME(), 1)
            """, (id_capturista, empleado_obj['plaza']))
            
            cursor.execute("SELECT codigo, id_incidencia FROM incidencias")
            mapa = {row[0]: row[1] for row in cursor.fetchall()}
            
            for item in empleado_obj['detalle_dias']:
                try:
                    cod = item['valor']
                    if not cod or cod == '-' or cod == '' or cod == 'A': continue
                    id_inc = mapa.get(cod)
                    
                    if not id_inc:
                        cursor.execute("INSERT INTO incidencias (codigo, nombre, Bandera) VALUES (%s, %s, 1)", (cod, f"AUTO_{cod}"))
                        id_inc = cursor.lastrowid; mapa[cod] = id_inc
                    
                    fecha = calcular_fecha_real(periodo, item['dia'])
                    if not fecha: continue
                    obs_full = empleado_obj.get('observaciones', '')
                    
                    cursor.execute("""
                        INSERT INTO reg_incidencias 
                        (id_plaza, codigo_incidencia, id_incidencia, fecha_incidencia, periodo, observaciones, bandera) 
                        VALUES (%s, %s, %s, %s, %s, %s, 1)
                    """, (empleado_obj['plaza'], cod, id_inc, fecha, periodo, obs_full))
                    
                    count += 1
                except: continue
            conn.commit()
        else: 
            errores.append(f"Plaza {empleado_obj['plaza']} no existe")
    except Exception as e: errores.append(str(e))
    finally: cursor.close(); conn.close()
    return count, errores

# --- RUTAS ---

@main_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        plaza = request.form['plaza']
        password_escrito = request.form['password']
        
        conn = get_db_connection()
        if not conn:
            flash("Error de conexión BD")
            return render_template('login.html')
        cursor = conn.cursor(dictionary=True)
        try:
            query = """
                SELECT U.id_usuario, U.id_plaza, U.id_rol, U.contrasena, 
                       E.nombre, E.paterno, E.materno, R.nombre as nombre_rol
                FROM USUARIOS U
                INNER JOIN EMPLEADOS E ON U.id_plaza = E.id_plaza
                INNER JOIN ROLES R ON U.id_rol = R.id_rol
                WHERE U.id_plaza = %s AND U.bandera = 1
            """
            cursor.execute(query, (plaza,))
            user = cursor.fetchone()
            
            if user and check_password_hash(user['contrasena'], password_escrito):
                # =======================================================
                # AQUÍ ACTIVAMOS EL TIEMPO DE EXPIRACIÓN DE LA SESIÓN
                # =======================================================
                session.permanent = True 
                
                session['id_usuario'] = user['id_usuario']
                session['id_plaza'] = user['id_plaza']
                session['id_rol'] = user['id_rol']
                session['nombre_completo'] = f"{user['nombre']} {user['paterno']} {user['materno']}"
                session['rol'] = user['nombre_rol']
                
                flash(f"Bienvenido, {session['nombre_completo']}")
                return redirect(url_for('main.index'))
            else:
                flash("Credenciales incorrectas")
        finally: cursor.close(); conn.close()
    return render_template('login.html')

@main_bp.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('main.login'))

@main_bp.route('/', methods=['GET', 'POST'])
def index():
    # Solo una definición de index
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    
    reportes = []; error = None; msg = None
    if request.method == 'POST':
        files = request.files.getlist('archivo')
        if not files or not files[0].filename: error = "Sin archivos"
        else:
            for f in files:
                if not f.filename: continue
                path = os.path.join(current_app.config['UPLOAD_FOLDER'], f.filename); f.save(path)
                ext = f.filename.lower()
                
                resultados = [] 
                err_msg = None
                
                # Procesar según extensión
                if ext.endswith('.xlsx'):
                    resultados, err_msg = procesar_excel(path)
                elif ext.endswith('.pdf'):
                    resultados, err_msg = procesar_pdf(path)
                
                if err_msg:
                    reportes.append({'archivo': f.filename, 'error': err_msg})
                else:
                    # Desempaquetar los múltiples reportes que pueda traer un solo archivo
                    for i, res in enumerate(resultados):
                        nombre_mostrar = f.filename
                        if len(resultados) > 1:
                            nombre_mostrar = f"{f.filename} (Parte {i+1})"
                            
                        reportes.append({
                            'archivo': nombre_mostrar,
                            'dependencia': res['dependencia'],
                            'periodo': res['periodo'],
                            'empleados': res['empleados']
                        })
            
            reportes = sanitizar_datos(reportes)
            if any(not r.get('error') for r in reportes): msg = "Vista Previa Generada."
            else: error = "Error procesando archivos."
            
    return render_template('index.html', reportes=reportes, error=error, mensaje=msg, codigos=CODIGOS_INCIDENCIAS)

@main_bp.route('/guardar_confirmado', methods=['POST'])
def guardar_confirmado():
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    
    data = request.form.get('datos_reportes')
    capturista_id = session['id_usuario']
    capturista_nombre = session['nombre_completo']
    
    if not data: flash("Faltan datos"); return redirect(url_for('main.index'))
    
    if not verificar_capturista(capturista_id):
        return render_template('imprimir.html', capturista_error=True, capturista=capturista_nombre, total_guardados=0, total_ignorados=0, reportes=[])

    reps = json.loads(data)
    total = 0; ignorados = []
    reportes_limpios = [] 
    
    for r in reps:
        if r.get('error'): continue
        empleados_guardados = []
        for e in r['empleados']:
            ins, errs = guardar_incidencias_bd(e, r['periodo'], r['dependencia'], capturista_id)
            es_error_plaza = any("no existe" in er for er in errs)
            
            if not es_error_plaza:
                empleados_guardados.append(e)
            
            total += ins
            ignorados.extend(errs)
            
        if empleados_guardados:
            nuevo_reporte = r.copy()
            nuevo_reporte['empleados'] = empleados_guardados
            reportes_limpios.append(nuevo_reporte)
    
    return render_template('imprimir.html', 
                           reportes=reportes_limpios, 
                           capturista=capturista_nombre, 
                           total_guardados=total, 
                           total_ignorados=len(ignorados),
                           capturista_error=False)


# --- API PARA BUSCAR EMPLEADO (AJAX) ---
@main_bp.route('/api/buscar_empleado/<plaza>', methods=['GET'])
def api_buscar_empleado(plaza):
    if 'id_usuario' not in session: 
        return jsonify({'encontrado': False, 'mensaje': 'Sesión caducada'}), 401

    conn = get_db_connection()
    if not conn: 
        return jsonify({'encontrado': False, 'mensaje': 'Error BD'}), 500
    
    cursor = conn.cursor(dictionary=True)
    try:
        # Hacemos JOIN para traer el nombre de la Categoria y Dependencia
        # Ajusta los nombres de tablas (CAT_CATEGORIAS, DEPENDENCIAS) si son diferentes en tu BD
        query = """
            SELECT 
                E.nombre, E.paterno, E.materno, 
                C.nombre as categoria, 
                D.nombre as dependencia
            FROM EMPLEADOS E
            LEFT JOIN CAT_CATEGORIAS C ON E.id_categoria = C.id_categoria
            LEFT JOIN DEPENDENCIAS D ON E.id_dependencia = D.id_dependencia
            WHERE E.id_plaza = %s
        """
        cursor.execute(query, (plaza,))
        empleado = cursor.fetchone()
        
        if empleado:
            nombre_completo = f"{empleado['nombre']} {empleado['paterno']} {empleado['materno']}"
            return jsonify({
                'encontrado': True,
                'nombre': nombre_completo,
                'categoria': empleado['categoria'] or 'SIN CATEGORÍA',
                'dependencia': empleado['dependencia'] or 'SIN DEPENDENCIA'
            })
        else:
            return jsonify({'encontrado': False, 'mensaje': 'Plaza no encontrada'})
            
    except Exception as e:
        return jsonify({'encontrado': False, 'mensaje': str(e)}), 500
    finally:
        cursor.close()
        conn.close()


@main_bp.route('/captura_individual', methods=['GET', 'POST'])
def captura_individual():
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    
    if request.method == 'POST':
        # 1. Obtener datos del formulario
        plaza = request.form.get('plaza')
        fecha_str = request.form.get('fecha')
        codigo = request.form.get('codigo')
        observaciones = request.form.get('observaciones', '').upper()
        periodo_manual = request.form.get('periodo') # Opcional: El usuario puede escribirlo
        
        conn = get_db_connection()
        if not conn:
            flash("Error de conexión a la base de datos")
            return redirect(request.url)
            
        cursor = conn.cursor()
        try:
            # 2. Validar que la Plaza Exista
            cursor.execute("SELECT id_plaza, nombre, paterno, materno FROM EMPLEADOS WHERE id_plaza = %s", (plaza,))
            empleado = cursor.fetchone()
            
            if not empleado:
                flash(f"❌ Error: La plaza {plaza} no existe en la base de datos.")
                return redirect(request.url)
            
            # 3. Preparar datos auxiliares
            # Si no escriben periodo, lo calculamos de la fecha (Ej: "ENERO 2025")
            fecha_obj = datetime.strptime(fecha_str, '%Y-%m-%d').date()
            if not periodo_manual:
                meses = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE"]
                quincena = "1RA" if fecha_obj.day <= 15 else "2DA"
                periodo_manual = f"{quincena} QUINCENA DE {meses[fecha_obj.month - 1]} DE {fecha_obj.year}"
            
            # Obtener ID de la incidencia (catálogo)
            cursor.execute("SELECT id_incidencia FROM incidencias WHERE codigo = %s", (codigo,))
            res_inc = cursor.fetchone()
            if res_inc:
                id_incidencia = res_inc[0]
            else:
                # Si el código no existe en el catálogo, lo creamos al vuelo (opcional, por seguridad)
                cursor.execute("INSERT INTO incidencias (codigo, nombre, Bandera) VALUES (%s, %s, 1)", (codigo, f"MANUAL_{codigo}"))
                id_incidencia = cursor.lastrowid

            # 4. INSERTAR EN reg_incidencias
            query_insert = """
                INSERT INTO reg_incidencias 
                (id_plaza, codigo_incidencia, id_incidencia, fecha_incidencia, periodo, observaciones, bandera) 
                VALUES (%s, %s, %s, %s, %s, %s, 1)
            """
            cursor.execute(query_insert, (plaza, codigo, id_incidencia, fecha_obj, periodo_manual, observaciones))
            id_registro_nuevo = cursor.lastrowid # ID del registro recién creado para la auditoría

            # 5. INSERTAR EN auditorias (Tu estructura solicitada)
            query_audit = """
                INSERT INTO auditorias 
                (id_usuario, tabla_afectada, id_registro_afectado, accion, fecha_modificacion, hora_modificacion, bandera) 
                VALUES (%s, %s, %s, %s, CURDATE(), CURTIME(), 1)
            """
            cursor.execute(query_audit, (
                session['id_usuario'],  # id_usuario (Capturista en sesión)
                'reg_incidencias',      # tabla_afectada
                plaza,                  # id_registro_afectado
                'INSERT_INDIVIDUAL',    # accion
            ))
            
            conn.commit()
            flash(f"✅ Incidencia '{codigo}' guardada correctamente para la plaza {plaza}.")
            
        except Exception as e:
            conn.rollback()
            flash(f"Error al guardar: {str(e)}")
        finally:
            cursor.close()
            conn.close()
            
    return render_template('captura_individual.html', codigos=CODIGOS_INCIDENCIAS)