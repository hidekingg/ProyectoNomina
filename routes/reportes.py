import pandas as pd
import mysql.connector
from flask import Blueprint, render_template, request, jsonify, send_file, session, redirect, url_for
from datetime import datetime, date
import io
import os
from openpyxl import load_workbook
from copy import copy

# Configuración de Blueprint
reportes_bp = Blueprint('reportes', __name__)

# Configuración de la Base de Datos
DB_CONFIG = { 'host': 'localhost', 'user': 'root', 'password': '', 'database': 'unachdb' }

def get_db_connection():
    try: return mysql.connector.connect(**DB_CONFIG)
    except Exception as e: print(f"Error DB: {e}"); return None

# --- VISTA PRINCIPAL ---
@reportes_bp.route('/')
def index():
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    
    conn = get_db_connection()
    if conn:
        cursor = conn.cursor(dictionary=True)
        # Obtener catálogos para los filtros
        cursor.execute("SELECT id_dependencia, nombre FROM dependencias")
        dependencias = cursor.fetchall()
        
        cursor.execute("SELECT DISTINCT codigo_incidencia FROM reg_incidencias ORDER BY codigo_incidencia")
        tipos_incidencia = cursor.fetchall()
        
        cursor.close(); conn.close()
    else:
        dependencias = []
        tipos_incidencia = []
    
    return render_template('reportes.html', dependencias=dependencias, tipos=tipos_incidencia)

# --- API: OBTENER DATOS (GRÁFICAS) ---
@reportes_bp.route('/api/stats', methods=['POST'])
def api_stats():
    filters = request.json
    conn = get_db_connection()
    if not conn: return jsonify({'success': False, 'error': 'No DB connection'}), 500

    cursor = conn.cursor(dictionary=True)
    
    # 1. Construcción dinámica de la Query WHERE
    where_clause = "WHERE 1=1"
    params = []
    
    if filters.get('dependencia'):
        where_clause += " AND E.id_dependencia = %s"
        params.append(filters['dependencia'])
        
    if filters.get('fecha_inicio'):
        where_clause += " AND R.fecha_incidencia >= %s"
        params.append(filters['fecha_inicio'])
        
    if filters.get('fecha_fin'):
        where_clause += " AND R.fecha_incidencia <= %s"
        params.append(filters['fecha_fin'])

    if filters.get('tipo_incidencia'):
        where_clause += " AND R.codigo_incidencia = %s"
        params.append(filters['tipo_incidencia'])

    try:
        # A. Estadísticas Generales
        q_general = f"""
            SELECT R.codigo_incidencia, COUNT(*) as total 
            FROM reg_incidencias R
            JOIN empleados E ON R.id_plaza = E.id_plaza
            {where_clause}
            GROUP BY R.codigo_incidencia
            ORDER BY total DESC
        """
        cursor.execute(q_general, params)
        stats_general = cursor.fetchall()
        
        # B. Top 5 Empleados
        q_top_emp = f"""
            SELECT E.nombre, E.paterno, R.id_plaza, COUNT(*) as total
            FROM reg_incidencias R
            JOIN empleados E ON R.id_plaza = E.id_plaza
            {where_clause}
            GROUP BY R.id_plaza
            ORDER BY total DESC
            LIMIT 5
        """
        cursor.execute(q_top_emp, params)
        stats_empleados = cursor.fetchall()
        
        # C. Evolución por Día (CORREGIDO: Volvemos a % simple)
        q_timeline = f"""
            SELECT DATE_FORMAT(R.fecha_incidencia, '%Y-%m-%d') as fecha, COUNT(*) as total
            FROM reg_incidencias R
            JOIN empleados E ON R.id_plaza = E.id_plaza
            {where_clause}
            GROUP BY fecha
            ORDER BY fecha
        """
        cursor.execute(q_timeline, params)
        stats_timeline = cursor.fetchall()

        return jsonify({
            'success': True,
            'general': stats_general,
            'top_empleados': stats_empleados,
            'timeline': stats_timeline
        })
        
    except Exception as e:
        print(f"Error API Stats: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        cursor.close(); conn.close()

# --- NUEVA SECCIÓN: REPORTE INDIVIDUAL (KARDEX) ---

@reportes_bp.route('/individual')
def individual():
    """Renderiza la página de reporte individual."""
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    return render_template('reporte_empleado.html')

@reportes_bp.route('/api/stats_empleado', methods=['POST'])
def api_stats_empleado():
    """Obtiene estadísticas detalladas de UN solo empleado con evolución mensual."""
    data = request.json
    plaza = data.get('plaza')
    f_ini = data.get('fecha_inicio')
    f_fin = data.get('fecha_fin')
    
    if not plaza: return jsonify({'success': False, 'error': 'Falta la plaza'}), 400

    conn = get_db_connection()
    if not conn: return jsonify({'success': False, 'error': 'No DB'}), 500
    
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Datos del Empleado (Perfil)
        q_perfil = """
            SELECT E.id_plaza, E.nombre, E.paterno, E.materno, 
                   D.nombre as dependencia, C.nombre as categoria
            FROM empleados E
            LEFT JOIN dependencias D ON E.id_dependencia = D.id_dependencia
            LEFT JOIN cat_categorias C ON E.id_categoria = C.id_categoria
            WHERE E.id_plaza = %s
        """
        cursor.execute(q_perfil, (plaza,))
        perfil = cursor.fetchone()
        
        if not perfil:
            return jsonify({'success': False, 'error': 'Empleado no encontrado'}), 404

        # Preparar filtros
        params_inc = [plaza]
        where_inc = "WHERE R.id_plaza = %s"
        
        if f_ini:
            where_inc += " AND R.fecha_incidencia >= %s"
            params_inc.append(f_ini)
        if f_fin:
            where_inc += " AND R.fecha_incidencia <= %s"
            params_inc.append(f_fin)

        # 2. Estadísticas de Incidencias (Conteo por tipo - Para Pastel/Barras)
        q_stats = f"""
            SELECT codigo_incidencia, COUNT(*) as total 
            FROM reg_incidencias R
            {where_inc}
            GROUP BY codigo_incidencia
        """
        cursor.execute(q_stats, params_inc)
        stats = cursor.fetchall()

        # 3. Evolución Temporal (Para Gráfica de Línea - Agrupado por MES)
        # Nota: Usamos %Y-%m para agrupar, pero luego formateamos bonito
        q_timeline = f"""
            SELECT DATE_FORMAT(R.fecha_incidencia, '%Y-%m') as mes_anio, 
                   COUNT(*) as total 
            FROM reg_incidencias R
            {where_inc}
            GROUP BY mes_anio
            ORDER BY mes_anio
        """
        cursor.execute(q_timeline, params_inc)
        timeline = cursor.fetchall()

        # 4. Historial Detallado (Lista completa)
        q_historial = f"""
            SELECT R.fecha_incidencia, R.codigo_incidencia, 
                   I.nombre as descripcion, R.observaciones
            FROM reg_incidencias R
            LEFT JOIN incidencias I ON R.codigo_incidencia = I.codigo
            {where_inc}
            ORDER BY R.fecha_incidencia DESC
        """
        cursor.execute(q_historial, params_inc)
        historial = cursor.fetchall()
        
        # Formatear fechas para JSON
        for h in historial:
            if h['fecha_incidencia']:
                h['fecha_incidencia'] = h['fecha_incidencia'].strftime('%Y-%m-%d')

        return jsonify({
            'success': True,
            'perfil': perfil,
            'stats': stats,
            'timeline': timeline, # <--- Nuevo dato para la gráfica de línea
            'historial': historial
        })

    except Exception as e:
        print(f"Error API Individual: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500
    finally:
        cursor.close(); conn.close()

# --- EXPORTAR EXCEL (CONFIRMADO: Plantilla nueva, B8 a J8) ---
@reportes_bp.route('/exportar_excel', methods=['POST'])
def exportar_excel():
    if 'id_usuario' not in session: return redirect(url_for('main.login'))
    
    # 1. Recibimos filtros
    dep = request.form.get('dependencia')
    f_ini = request.form.get('fecha_inicio')
    f_fin = request.form.get('fecha_fin')
    
    conn = get_db_connection()
    if not conn: return "Error de conexión", 500

    # 2. Consultamos los datos
    query = """
        SELECT 
            R.id_plaza, 
            E.nombre, 
            E.paterno, 
            E.materno, 
            D.nombre as dependencia, 
            R.codigo_incidencia, 
            I.nombre as descripcion_incidencia, 
            R.fecha_incidencia, 
            R.observaciones
        FROM reg_incidencias R
        JOIN empleados E ON R.id_plaza = E.id_plaza
        LEFT JOIN dependencias D ON E.id_dependencia = D.id_dependencia
        LEFT JOIN incidencias I ON R.codigo_incidencia = I.codigo
        WHERE 1=1
    """
    params = []
    
    if dep:
        query += " AND E.id_dependencia = %s"
        params.append(dep)
    if f_ini:
        query += " AND R.fecha_incidencia >= %s"
        params.append(f_ini)
    if f_fin:
        query += " AND R.fecha_incidencia <= %s"
        params.append(f_fin)
        
    # Leemos con Pandas
    df = pd.read_sql(query, conn, params=params)
    conn.close()
    
    # 3. Cargar Plantilla
    plantilla_path = os.path.join('static', 'plantillas', 'reporte_base.xlsx')
    
    if not os.path.exists(plantilla_path):
        return "Error: No se encontró el archivo 'static/plantillas/reporte_base.xlsx'", 404

    wb = load_workbook(plantilla_path)
    ws = wb.active

    # 4. Escribir Encabezados
    nombre_dep = "Todas las Dependencias"
    if not df.empty and dep:
        nombre_dep = df.iloc[0]['dependencia']
        
    ws['E4'] = nombre_dep
    ws['E5'] = f"{f_ini} al {f_fin}" if f_ini and f_fin else "Histórico Completo"

    # 5. Escribir Datos
    fila_inicio = 8  
    registros = df.values.tolist()

    for i, fila in enumerate(registros):
        idx_row = fila_inicio + i
        
        # Escribimos datos (B2 a J10)
        ws.cell(row=idx_row, column=2, value=fila[0])   # B: Plaza
        ws.cell(row=idx_row, column=3, value=fila[1])   # C: Nombre
        ws.cell(row=idx_row, column=4, value=fila[2])   # D: Paterno
        ws.cell(row=idx_row, column=5, value=fila[3])   # E: Materno
        ws.cell(row=idx_row, column=6, value=fila[4])   # F: Dependencia
        ws.cell(row=idx_row, column=7, value=fila[5])   # G: Codigo
        ws.cell(row=idx_row, column=8, value=fila[6])   # H: Descripcion
        ws.cell(row=idx_row, column=9, value=fila[7])   # I: Fecha
        ws.cell(row=idx_row, column=10, value=fila[8])  # J: Observaciones

        # Copiar estilo
        if idx_row > fila_inicio:
            for col in range(2, 11): 
                celda_plantilla = ws.cell(row=fila_inicio, column=col)
                celda_nueva = ws.cell(row=idx_row, column=col)

                if celda_plantilla.has_style:
                    celda_nueva.font = copy(celda_plantilla.font)
                    celda_nueva.border = copy(celda_plantilla.border)
                    celda_nueva.fill = copy(celda_plantilla.fill)
                    celda_nueva.number_format = copy(celda_plantilla.number_format)
                    celda_nueva.alignment = copy(celda_plantilla.alignment)

    # 6. Guardar y Enviar
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    
    return send_file(
        output, 
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True, 
        download_name=f'Reporte_Incidencias_{date.today()}.xlsx'
    )