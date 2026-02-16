import pandas as pd
import pdfplumber
import re
import numpy as np
from datetime import date
from functools import wraps
from flask import session, flash, redirect, url_for, abort

# CONSTANTES DE ROLES (Basado en tu SQL)
ROL_ADMIN = 1
ROL_CAPTURISTA = 2

# Constantes
CODIGOS_INCIDENCIAS = {
    'A': 'ASISTENCIA', 'F': 'FALTA', 'R': 'RETARDOS', 'PE': 'PERMISO ECONOMICO',
    'DF': 'DIA FESTIVO', 'VC': 'VACACIONES', 'NFS': 'NO FIRMO SALIDA', 
    'NFE': 'NO FIRMO ENTRADA', 'CT': 'CERTIFICADO MEDICO TEMPORAL',
    'PA': 'PERMISO ADICIONAL', 'P': 'PERMISO', 'C': 'COMISION', 'T': 'TESIS', 
    'B': 'BECA', 'FT': 'FALTA POR TIEMPO', 'PO': 'PERMISO ONOMASTICO', 
    'PS': 'PERMISO SINDICAL', 'PD': 'PERMISO POR DECESO', 'OT': 'ORDEN DE TRASLADO C-44',
    'PP': 'PERMISO DE PATERNIDAD', 'PSGS': 'PERMISO SIN GOCE DE SUELDO',
    'PCGS': 'PERMISO CON GOCE DE SUELDO', 'LM': 'LICENCIA MEDICA', 
    'HE': 'HORAS DE ESTUDIO', 'CC': 'CONFINAMIENTO COVID-19'
}

def limpiar_texto_seguro(valor):
    if pd.isna(valor) or valor is None: return ""
    txt = str(valor).strip().upper()
    if txt.endswith('.0'): txt = txt[:-2]
    if txt in ['NAN', 'NAT', 'NONE', 'NULL']: return ""
    txt = txt.replace('\n', ' ').replace('\r', '')
    return txt.strip()

def calcular_fecha_real(periodo_str, dia_num):
    try:
        texto = periodo_str.upper()
        # Buscamos '20' seguido de dos digitos (ej: 2024, 2025)
        match_anio = re.search(r'20\d{2}', texto)
        
        # Si encuentra el año en el texto del periodo, lo usa. Si no, usa el actual.
        anio = int(match_anio.group(0)) if match_anio else date.today().year
        
        meses = {'ENERO': 1, 'FEBRERO': 2, 'MARZO': 3, 'ABRIL': 4, 'MAYO': 5, 'JUNIO': 6,
                 'JULIO': 7, 'AGOSTO': 8, 'SEPTIEMBRE': 9, 'OCTUBRE': 10, 'NOVIEMBRE': 11, 'DICIEMBRE': 12}
        
        mes = next((v for k, v in meses.items() if k in texto), 0)
        if mes == 0: return None
        return date(anio, mes, int(dia_num))
    except: return None

def sanitizar_datos(obj):
    try:
        if isinstance(obj, list): return [sanitizar_datos(x) for x in obj]
        if isinstance(obj, dict): return {k: sanitizar_datos(v) for k, v in obj.items()}
        if obj is None: return ""
        if isinstance(obj, (int, float)): 
            if pd.isna(obj): return ""
            return obj
        return limpiar_texto_seguro(obj)
    except: return ""

def crear_objeto_empleado(plaza, nombre, cat, obs):
    return {'plaza': plaza, 'nombre': nombre, 'categoria': cat, 'observaciones': obs, 'conteo': {}, 'total_asistencias': 0, 'detalle_dias': []}

def analizar_incidencia(emp, dia, val):
    val_clean = limpiar_texto_seguro(val)
    if not val_clean or val_clean == '-': 
        emp['detalle_dias'].append({'dia': dia, 'valor': '-'})
        return

    # Lógica "A" repetida
    codigos_regex = sorted(CODIGOS_INCIDENCIAS.keys(), key=len, reverse=True)
    if 'A' not in codigos_regex: codigos_regex.append('A')
    
    patron = '|'.join(map(re.escape, codigos_regex))
    encontrados = re.findall(f"({patron})", val_clean)
    
    valor_final = val_clean 
    if encontrados:
        valor_final = encontrados[0]
    elif len(val_clean) > 2 and 'A' in val_clean: 
        valor_final = 'A'

    emp['detalle_dias'].append({'dia': dia, 'valor': valor_final})
    
    if valor_final in CODIGOS_INCIDENCIAS: 
        emp['conteo'][valor_final] = emp['conteo'].get(valor_final, 0) + 1
    if valor_final == 'A': 
        emp['total_asistencias'] += 1

def buscar_metadatos(texto_completo):
    """ Búsqueda Quirúrgica de Metadatos """
    # Convertimos a lista de líneas limpias
    lines = [l.strip() for l in texto_completo.split('\n') if l.strip()]
    
    per = "PERIODO DESCONOCIDO"
    dep = "DEPENDENCIA DESCONOCIDA"
    
    # --- CORRECCIÓN AQUÍ ---
    # Se agregó (?:\s+DE\s+20\d{2})? al final de cada grupo para capturar el año si existe
    patron_periodo = re.compile(r'((?:1\s*ERA|2\s*DA|PRIMERA|SEGUNDA|1RA|2DA)\s+QUINCENA\s+DE\s+[A-Z]+(?:\s+DE\s+20\d{2})?|(?:\d{1,2})\s+(?:AL|A)\s+(?:\d{1,2})\s+DE\s+[A-Z]+(?:\s+DE\s+20\d{2})?)', re.IGNORECASE)

    for i, line in enumerate(lines):
        line_upper = line.upper()
        
        # --- DEPENDENCIA ---
        if dep == "DEPENDENCIA DESCONOCIDA":
            if "DEPENDENCIA" in line_upper or "ADSCRIPCION" in line_upper:
                raw = line_upper.split(":", 1)[-1].strip()
                if not raw and i+1 < len(lines): raw = lines[i+1].upper()
                clean_dep = re.split(r'(PERIODO|FECHA|NO\.|CLAVE)', raw)[0].strip()
                if len(clean_dep) > 3: dep = clean_dep
            elif line_upper.startswith(("FACULTAD", "ESCUELA", "DIRECCION", "DIRECCIÓN", "CENTRO")):
                if "UNIVERSIDAD" not in line_upper: 
                    clean_dep = re.split(r'(PERIODO|FECHA|NO\.|CLAVE)', line_upper)[0].strip()
                    dep = clean_dep

        # --- PERIODO ---
        if per == "PERIODO DESCONOCIDO":
            # Intento A: Regex directo
            match = patron_periodo.search(line_upper)
            if match:
                per = match.group(1).strip()
            
            # Intento B: Etiqueta "PERIODO:"
            elif "PERIODO" in line_upper or "FECHA:" in line_upper:
                raw = line_upper.split(":", 1)[-1].strip()
                if not raw and i+1 < len(lines): raw = lines[i+1].upper()
                if any(x in raw for x in ["ENERO","FEBRERO","MARZO","ABRIL","MAYO","JUNIO","JULIO","AGOSTO","SEPTIEMBRE","OCTUBRE","NOVIEMBRE","DICIEMBRE","QUINCENA"]):
                    clean_per = re.split(r'(PLAZA|NO\.|NOMBRE)', raw)[0].strip()
                    per = clean_per

    return per, dep

# --- PROCESAMIENTO EXCEL ---
def procesar_excel(filepath):
    try:
        df_meta = pd.read_excel(filepath, header=None, nrows=20)
        texto_dump = ""
        for row in df_meta.values:
            fila = " ".join([str(x) for x in row if pd.notna(x) and str(x).upper() != 'NAN'])
            texto_dump += fila + "\n"
            
        periodo, dependencia = buscar_metadatos(texto_dump)
        
        df = pd.read_excel(filepath, header=None)
        
        fila_header = -1
        col_map = {'PLAZA': -1, 'NOMBRE': -1, 'CATEGORIA': -1, 'OBSERVACIONES': -1}
        HEADER_VARIANTS = ['PLAZA', 'NO.', 'NUMERO', 'No.', 'NÚMERO', 'CLAVE']
        
        for i in range(min(30, len(df))):
            row = [limpiar_texto_seguro(x) for x in df.iloc[i].values]
            if any(h in row for h in HEADER_VARIANTS):
                fila_header = i
                for c_idx, val in enumerate(row):
                    if any(h == val for h in HEADER_VARIANTS): col_map['PLAZA'] = c_idx
                    elif "NOMBRE" in val: col_map['NOMBRE'] = c_idx
                    elif "CATEGORIA" in val: col_map['CATEGORIA'] = c_idx
                    elif "OBSERVACIONES" in val: col_map['OBSERVACIONES'] = c_idx
                break
        
        if fila_header == -1 or col_map['PLAZA'] == -1: 
            return [], "Excel: No se encontró columna PLAZA."

        dias_map = {}
        row_head = [limpiar_texto_seguro(x) for x in df.iloc[fila_header].values]
        for c_idx, val in enumerate(row_head):
            if val.isdigit() and 1 <= int(val) <= 31: dias_map[val] = c_idx
            
        if not dias_map and (fila_header + 1) < len(df):
            row_next = [limpiar_texto_seguro(x) for x in df.iloc[fila_header+1].values]
            for c_idx, val in enumerate(row_next):
                if val.isdigit() and 1 <= int(val) <= 31: dias_map[val] = c_idx
            if dias_map: fila_header += 1

        if not dias_map: return [], "Excel: No se encontraron días (1-31)."
        dias_ord = sorted(dias_map.keys(), key=int)
        
        res = []
        for i in range(fila_header + 1, len(df)):
            row = df.iloc[i]
            if col_map['PLAZA'] >= len(row): continue
            
            plaza = limpiar_texto_seguro(row[col_map['PLAZA']])
            if not plaza or not any(c.isdigit() for c in plaza): continue
            
            nombre = row[col_map['NOMBRE']] if col_map['NOMBRE'] != -1 else ""
            cat = row[col_map['CATEGORIA']] if col_map['CATEGORIA'] != -1 else ""
            obs = row[col_map['OBSERVACIONES']] if col_map['OBSERVACIONES'] != -1 else ""
            
            emp = crear_objeto_empleado(str(plaza), str(nombre), str(cat), str(obs))
            
            for d in dias_ord:
                c_dia = dias_map[d]
                if c_dia < len(row):
                    analizar_incidencia(emp, d, row[c_dia])
            res.append(emp)
            
        return [{'periodo': periodo, 'dependencia': dependencia, 'empleados': res}], None

    except Exception as e: return [], f"Error Excel: {str(e)}"

# --- PROCESAMIENTO PDF DIGITAL ---
def procesar_pdf(filepath):
    try:
        reportes_detectados = []
        
        with pdfplumber.open(filepath) as pdf:
            current_periodo = None
            current_dependencia = "Desconocida"
            empleados_acumulados = []
            HEADER_VARIANTS = ['PLAZA', 'NO.', 'NUMERO', 'No.', 'NÚMERO']

            for page in pdf.pages:
                text_pag = page.extract_text() or ""
                nuevo_per, nueva_dep = buscar_metadatos(text_pag)
                
                if nuevo_per != "PERIODO DESCONOCIDO":
                    if current_periodo and nuevo_per != current_periodo:
                        if empleados_acumulados:
                            reportes_detectados.append({
                                'periodo': current_periodo,
                                'dependencia': current_dependencia,
                                'empleados': empleados_acumulados
                            })
                            empleados_acumulados = []
                    current_periodo = nuevo_per
                
                if nueva_dep != "DEPENDENCIA DESCONOCIDA":
                    current_dependencia = nueva_dep

                tbl = page.extract_table()
                if not tbl: continue
                
                h_idx = -1
                col_indices = {'PLAZA': -1, 'NOMBRE': -1, 'CATEGORIA': -1, 'OBS': -1}
                
                for i, row in enumerate(tbl):
                    row_clean = [limpiar_texto_seguro(c) for c in row]
                    if any(h in row_clean for h in HEADER_VARIANTS):
                        h_idx = i
                        for c_idx, val in enumerate(row_clean):
                            if any(h == val for h in HEADER_VARIANTS): col_indices['PLAZA'] = c_idx
                            elif "NOMBRE" in val: col_indices['NOMBRE'] = c_idx
                            elif "CATEGORIA" in val: col_indices['CATEGORIA'] = c_idx
                            elif "OBSERVACIONES" in val: col_indices['OBS'] = c_idx
                        break
                
                if h_idx == -1: continue 
                
                dias_map = {}
                row_head = [limpiar_texto_seguro(c) for c in tbl[h_idx]]
                for c_idx, val in enumerate(row_head):
                    if val.isdigit() and 1 <= int(val) <= 31: dias_map[val] = c_idx
                
                start_row = h_idx + 1
                if not dias_map and start_row < len(tbl):
                    row_next = [limpiar_texto_seguro(c) for c in tbl[start_row]]
                    for c_idx, val in enumerate(row_next):
                        if val.isdigit() and 1 <= int(val) <= 31: dias_map[val] = c_idx
                    if dias_map: start_row += 1

                dias_ord = sorted(dias_map.keys(), key=int)
                
                if col_indices['NOMBRE'] == -1: col_indices['NOMBRE'] = col_indices['PLAZA'] + 1
                if col_indices['OBS'] == -1: col_indices['OBS'] = len(tbl[0]) - 1

                for i in range(start_row, len(tbl)):
                    row = tbl[i]
                    if col_indices['PLAZA'] >= len(row): continue
                    
                    plaza = limpiar_texto_seguro(row[col_indices['PLAZA']])
                    if not plaza or not any(c.isdigit() for c in plaza): continue
                    
                    nombre = row[col_indices['NOMBRE']] if col_indices['NOMBRE'] < len(row) else ""
                    cat = row[col_indices['CATEGORIA']] if col_indices['CATEGORIA'] > -1 and col_indices['CATEGORIA'] < len(row) else ""
                    obs = row[col_indices['OBS']] if col_indices['OBS'] > -1 and col_indices['OBS'] < len(row) else ""
                    
                    nombre = str(nombre).replace('\n', ' ')
                    
                    emp = crear_objeto_empleado(plaza, nombre, cat, obs)
                    
                    for d in dias_ord:
                        c_dia = dias_map[d]
                        val = row[c_dia] if c_dia < len(row) else ''
                        analizar_incidencia(emp, d, val)
                        
                    empleados_acumulados.append(emp)

            if empleados_acumulados:
                reportes_detectados.append({
                    'periodo': current_periodo or "PERIODO DESCONOCIDO",
                    'dependencia': current_dependencia,
                    'empleados': empleados_acumulados
                })

        return reportes_detectados, None

    except Exception as e: return [], f"Error PDF: {str(e)}"

def procesar_pdf_ocr(filepath):
    return [], "OCR Desactivado."

def admin_required(f):
    """
    Decorador para restringir el acceso solo a Administradores (Rol 1).
    Si no es admin, lo redirige al inicio o lanza un error 403.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # 1. Verificar si está logueado
        if 'id_usuario' not in session:
            flash("Debes iniciar sesión.", "warning")
            return redirect(url_for('main.login'))
        
        # 2. Verificar si es Administrador
        # Aseguramos que sea entero para la comparación
        if int(session.get('id_rol', 0)) != ROL_ADMIN:
            flash("⛔ Acceso Denegado: No tienes permisos de Administrador.", "danger")
            # Opción A: Redirigir al inicio
            return redirect(url_for('main.index'))
            # Opción B: Abortar con error 403 (Prohibido)
            # abort(403) 
            
        return f(*args, **kwargs)
    return decorated_function